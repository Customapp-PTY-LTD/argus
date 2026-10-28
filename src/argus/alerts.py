"""Telling the user the broker is down - and why.

Until now a broker failure was only a line in runner.log. On 2026-10-26/27 the
MetaApi credits ran out, the runner crash-looped ~2,800 times on
`ForbiddenException: To allow trading account deployment please top up your
account`, and the only email that could notice was a once-a-day check.

This module is the pure half: classify a failure, and a small state machine
that decides WHEN to email. It has no network and no clock of its own, so it
is unit-testable; the runner does the sending (runner._notify).

Policy (user, 2026-10-27: "let me know"):
  - mail once the broker has been failing CONTINUOUSLY for DOWN_AFTER_S. MetaApi
    is genuinely flaky (840 connect attempts for 172 successes in one log), so a
    blip must not page anyone;
  - one email per incident, then a reminder every REMIND_EVERY_S while it lasts;
  - one "recovered" email, only if a "down" email went out.
"""

import datetime
import time

DOWN_AFTER_S = 600            # failing this long before the first email
REMIND_EVERY_S = 6 * 3600     # "still down" cadence
FAILING_CYCLES = 3            # consecutive failures before the portal says disconnected


def classify(detail: str) -> tuple[str, str]:
    """(kind, what-to-do) for a broker failure message.

    kind: credits | token | exness | metaapi. Matched on text because the SDK
    raises its own exception types; healthcheck formats `Type: message`, and
    the runner does the same, so the class name is in the string too.
    """
    low = (detail or "").lower()
    if "top up" in low or "forbidden" in low:
        return ("credits",
                "MetaApi refused to deploy the trading account: its credits are "
                "exhausted. Top up at app.metaapi.cloud (billing). argus keeps "
                "retrying and reconnects by itself within a few minutes of the "
                "top-up - no restart needed.")
    if "unauthorized" in low or "invalid token" in low:
        return ("token",
                "MetaApi rejected the token. Issue a new one at app.metaapi.cloud "
                "and write it to /argus/settings_toml in SSM.")
    if "not able to connect to your broker" in low or (
            "broker" in low and "connect" in low):
        return ("exness",
                "MetaApi is up but cannot reach Exness. The demo account may "
                "have been deactivated for idleness (2026-09-07 needed a fresh "
                "demo).")
    return ("metaapi", "MetaApi is unreachable or failing; see the detail below.")


def _fmt_minutes(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m} min" if m < 120 else f"{m // 60} h {m % 60} min"


def _wrap(title: str, colour: str, body: str, detail: str) -> str:
    return (
        '<div style="font-family:-apple-system,Segoe UI,sans-serif;max-width:620px">'
        f'<h2 style="margin:0 0 8px;color:{colour}">{title}</h2>'
        f'<p style="margin:0 0 12px">{body}</p>'
        f'<p style="margin:0;font-size:12px;color:#5f6368">Last error: {detail}</p>'
        "</div>")


def _down_message(detail: str, down_s: float, reminder: bool) -> tuple[str, str]:
    kind, advice = classify(detail)
    head = {"credits": "METAAPI CREDITS EXHAUSTED",
            "token": "METAAPI TOKEN REJECTED",
            "exness": "EXNESS UNREACHABLE"}.get(kind, "BROKER DOWN")
    prefix = "STILL DOWN: " if reminder else ""
    subject = f"argus: {prefix}{head} - not trading"
    body = (f"argus has not been able to reach its broker for "
            f"<b>{_fmt_minutes(down_s)}</b> and is not trading. {advice} "
            f"Positions already open keep their broker-side stop and target.")
    return subject, _wrap(f"{prefix}{head}", "#b3261e", body, detail[:300])


def _recovered_message(down_s: float) -> tuple[str, str]:
    return ("argus: broker recovered - trading again",
            _wrap("Broker recovered", "#1e7e34",
                  f"argus is connected again after about {_fmt_minutes(down_s)}.",
                  "none"))


def restart_message(reason: str) -> tuple[str, str]:
    """The runner is about to exit so systemd restarts it (watchdog, or
    repeated hung broker steps)."""
    body = (f"{reason} It is exiting so the service restarts cleanly, which "
            f"takes about ten seconds. Positions already open keep their "
            f"broker-side stop and target. Details are in "
            f"/var/log/argus/runner.log.")
    return ("argus: runner was stuck - restarting itself",
            _wrap("Runner stuck, restarting", "#b3261e", body, "watchdog"))


class BrokerWatch:
    """Consecutive-failure tracker. fail()/ok() return an email to send, or None."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._streak = 0
        self._since = None
        self._alerted_at = None

    @property
    def failing(self) -> bool:
        return self._streak >= FAILING_CYCLES

    def fail(self, detail: str):
        now = self._clock()
        if self._streak == 0:
            self._since = now
        self._streak += 1
        down_s = now - self._since
        if down_s < DOWN_AFTER_S:
            return None
        if self._alerted_at is not None and now - self._alerted_at < REMIND_EVERY_S:
            return None
        reminder = self._alerted_at is not None
        self._alerted_at = now
        return _down_message(detail, down_s, reminder)

    def ok(self):
        msg = None
        if self._alerted_at is not None:
            msg = _recovered_message(self._clock() - self._since)
        self._streak = 0
        self._since = None
        self._alerted_at = None
        return msg


def credits_days_left(settings: dict, today: datetime.date | None = None):
    """(date, days_left) from the optional [metaapi] credits_until, else (None, None).

    MetaApi has no balance endpoint we could confirm, so the early warning is a
    date the user records after each top-up (read it off the MetaApi billing
    page). TOML gives a bare date as datetime.date, a quoted one as str.
    """
    raw = (settings.get("metaapi") or {}).get("credits_until")
    if not raw:
        return None, None
    try:
        until = datetime.date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None, None
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    return until, (until - today).days
