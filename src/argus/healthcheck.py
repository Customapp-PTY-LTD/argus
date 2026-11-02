"""Daily health check: is the broker reachable, and will it still be tomorrow?

Two layers fail independently and need telling apart:

  MetaApi  - the cloud bridge. Its token is a 90-day JWT, so the single
             most likely way this bot dies quietly is the token lapsing
             while everything else keeps running and failing.
  Exness   - the broker behind it. On 2026-09-07 Exness deactivated the
             demo after ~21 days idle; restoring it did not bring the
             login back and a fresh demo was needed. MetaApi reports that
             as "not able to connect to your broker" - a different fault
             from an expired token, needing a different fix.

Emails ONLY when something is wrong or about to be. A check that mails
every day is a check you stop reading.

MetaApi is genuinely flaky - one log sample showed 840 connection attempts
for 172 successful connects - so a single timeout is not an incident. The
broker probe retries before it will cry wolf.

Run:  python -m argus healthcheck [--dry-run] [--force-email]
Exit: 0 healthy, 1 degraded (email sent), 2 degraded and the email could NOT
be sent (the systemd unit shows failed - a silent alert is the worst outcome)

This is the once-a-day backstop. The runner itself emails within ~10 minutes of
the broker going down (alerts.BrokerWatch); this check also covers what the
runner cannot see from inside - a wedged service, a dead token, and the
credits_until countdown.
"""

import argparse
import asyncio
import datetime
import json

from . import config
from .alerts import classify, credits_days_left
from .broker.metaapi_client import BrokerError, MetaApiBroker
from .credentials import never_expires, token_expiry
from .report import send
from .storage.supabase_client import SupabaseClient

# Mail on these day-counts only (user, 2026-10-13). A daily nag from three
# weeks out is noise you filter, and then the one that matters is filtered
# too. Silent otherwise; expiry itself always alerts.
TOKEN_ALERT_DAYS = (7, 5, 3, 2, 1)
TOKEN_CRIT_DAYS = 3         # wording turns urgent at and below this
BROKER_TRIES = 3            # MetaApi flakiness: never alert on one timeout
HEARTBEAT_STALE_MIN = 15


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


RENEW_HINT = ("Issue a new key at app.metaapi.cloud and paste it in the portal "
              "(Settings > Broker connection).")


async def probe_broker(settings: dict) -> dict:
    """Connect for real. Distinguishes 'MetaApi down' from 'broker gone'."""
    cfg = settings.get("metaapi") or {}
    if not cfg.get("token") or not cfg.get("account_id"):
        return {"ok": False, "layer": "config",
                "detail": "no MetaApi token or account_id in settings"}
    last = None
    for attempt in range(1, BROKER_TRIES + 1):
        broker = MetaApiBroker(cfg["token"], cfg["account_id"])
        try:
            info = await broker.connect()
            return {"ok": True, "attempt": attempt,
                    "login": info.get("login"), "server": info.get("server"),
                    "currency": info.get("currency"), "equity": info.get("equity"),
                    "balance": info.get("balance")}
        except BrokerError as e:
            last = str(e)
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
        if attempt < BROKER_TRIES:
            await asyncio.sleep(10 * attempt)
    # Which layer failed? credits | token | exness | metaapi (see alerts.classify).
    # Credits show as ForbiddenException "please top up your account" when the
    # deploy call is refused - seen in runner.log 2026-10-27.
    layer = classify(last)[0]
    return {"ok": False, "layer": layer, "detail": last,
            "attempts": BROKER_TRIES}


def check(settings: dict) -> dict:
    out = {"at": _utc_now().isoformat(), "problems": [], "notes": []}

    mcfg = settings.get("metaapi") or {}
    exp, days = token_expiry(mcfg.get("token", ""))
    out["token_expires"] = exp.isoformat() if exp else None
    out["token_days_left"] = days
    out["token_source"] = mcfg.get("token_source", "settings")
    out["token_unlimited"] = exp is None and never_expires(mcfg.get("token", ""))
    if out["token_unlimited"]:
        # An unlimited key never needs renewing: a note, never a renewal mail.
        out["notes"].append(
            f"MetaApi token has no expiry (unlimited key from the {out['token_source']})")
    elif days is None:
        out["problems"].append("MetaApi token could not be decoded - is it valid?")
    elif days <= 0:
        out["problems"].append(
            f"MetaApi token EXPIRED on {exp:%Y-%m-%d}. The bot cannot trade "
            f"until a new one is in. {RENEW_HINT} (Or write it to "
            f"/argus/settings_toml in SSM.)")
    elif days in TOKEN_ALERT_DAYS:
        urgency = ("Renew TODAY." if days <= TOKEN_CRIT_DAYS
                   else "Renew this week.")
        out["problems"].append(
            f"MetaApi token expires in {days} "
            f"day{'s' if days != 1 else ''} ({exp:%Y-%m-%d}). {urgency} "
            f"{RENEW_HINT}")
    else:
        # Tracked and reported in the body, but not a reason to mail.
        out["notes"].append(
            f"MetaApi token has {days} days left (expires {exp:%Y-%m-%d}, "
            f"key from the {out['token_source']}); "
            f"next reminder at {max([d for d in TOKEN_ALERT_DAYS if d < days], default=0)} days")

    # MetaApi credits: no balance endpoint we could confirm, so the warning is
    # a date the user records after each top-up ([metaapi] credits_until).
    # Same 7/5/3/2/1 countdown as the token; silent when not configured.
    until, cdays = credits_days_left(settings)
    out["credits_until"] = until.isoformat() if until else None
    out["credits_days_left"] = cdays
    if until is None:
        out["notes"].append(
            "no [metaapi] credits_until set - no early warning before MetaApi "
            "credits run out (the runner still emails once it is down)")
    elif cdays <= 0:
        out["problems"].append(
            f"MetaApi credits were due to run out on {until:%Y-%m-%d}. Top up at "
            f"app.metaapi.cloud, then set credits_until in /argus/settings_toml "
            f"(ignore this if you already topped up and only the date is stale).")
    elif cdays in TOKEN_ALERT_DAYS:
        urgency = "Top up TODAY." if cdays <= TOKEN_CRIT_DAYS else "Top up this week."
        out["problems"].append(
            f"MetaApi credits are due to run out in {cdays} "
            f"day{'s' if cdays != 1 else ''} ({until:%Y-%m-%d}). {urgency} Then "
            f"update credits_until in /argus/settings_toml.")
    else:
        out["notes"].append(
            f"MetaApi credits last until {until:%Y-%m-%d} ({cdays} days)")

    probe = asyncio.run(probe_broker(settings))
    out["broker"] = probe
    if not probe["ok"]:
        if probe["layer"] in ("credits", "token"):
            out["problems"].append(
                f"{classify(probe['detail'])[1]} Detail: {probe['detail']}")
        elif probe["layer"] == "exness":
            out["problems"].append(
                f"EXNESS unreachable after {probe.get('attempts')} attempts. The "
                f"demo account may have been deactivated for idleness, which "
                f"happened on 2026-09-07 and needed a fresh demo - restoring the "
                f"old one did not work. Detail: {probe['detail']}")
        else:
            out["problems"].append(
                f"MetaApi unreachable after {probe.get('attempts')} attempts "
                f"({probe['layer']}): {probe['detail']}")
    else:
        out["notes"].append(
            f"broker ok on attempt {probe['attempt']}: {probe['login']}@"
            f"{probe['server']} {probe['currency']} equity "
            f"{probe['equity']:,.2f}")

    try:
        sb = SupabaseClient(settings["supabase"]["url"],
                            settings["supabase"]["service_role_key"])
        row = sb.select_one("bot_status", {"id": 1}, "state,last_heartbeat") or {}
        hb = row.get("last_heartbeat")
        if hb:
            age = (_utc_now() - datetime.datetime.fromisoformat(
                hb.replace("Z", "+00:00"))).total_seconds() / 60
            out["heartbeat_age_min"] = round(age, 1)
            out["state"] = row.get("state")
            if age > HEARTBEAT_STALE_MIN:
                out["problems"].append(
                    f"runner heartbeat is {age:.0f} minutes old (state="
                    f"{row.get('state')}) - the service may be wedged.")
            else:
                out["notes"].append(
                    f"runner alive, heartbeat {age:.1f} min old, state={row.get('state')}")
    except Exception as e:
        out["problems"].append(f"could not read bot_status: {type(e).__name__}: {e}")

    out["healthy"] = not out["problems"]
    return out


def render(r: dict) -> str:
    rows = "".join(
        f'<tr><td style="padding:6px 0;color:#b3261e">{p}</td></tr>'
        for p in r["problems"])
    notes = "".join(
        f'<tr><td style="padding:4px 0;color:#5f6368">{n}</td></tr>'
        for n in r["notes"])
    token_line = ("Token has no expiry (unlimited key)."
                  if r.get("token_unlimited") else
                  f"Token expires {str(r.get('token_expires'))[:10]} "
                  f"({r.get('token_days_left')} days).")
    return f"""<div style="font-family:-apple-system,Segoe UI,sans-serif;max-width:620px">
<h2 style="margin:0 0 4px">argus broker check</h2>
<div style="color:#5f6368;font-size:13px">{r['at'][:19]} UTC</div>
<table style="width:100%;border-collapse:collapse;margin-top:14px">{rows}</table>
<hr style="border:0;border-top:1px solid #e0e0e0;margin:16px 0">
<table style="width:100%;border-collapse:collapse;font-size:13px">{notes}</table>
<div style="margin-top:14px;font-size:12px;color:#5f6368">
{token_line}
Sent only when something needs attention.</div></div>"""


def run(dry_run: bool = False, force_email: bool = False) -> int:
    settings = config.load()
    r = check(settings)
    print(json.dumps({k: v for k, v in r.items() if k != "broker"}, indent=1))
    print(f"broker: {r['broker']}")
    if r["healthy"] and not force_email:
        print("healthy - no email sent")
        return 0
    # A token with three weeks left is a warning, not an outage. Saying
    # FAILED for both teaches you to ignore the word.
    down = not r["broker"]["ok"] or (r.get("token_days_left") or 1) <= 0
    if down:
        what = ({"exness": "EXNESS DOWN",
                 "credits": "METAAPI CREDITS EXHAUSTED",
                 "token": "METAAPI TOKEN REJECTED"}.get(r["broker"].get("layer"))
                or ("METAAPI DOWN" if not r["broker"]["ok"] else "TOKEN EXPIRED"))
        subject = f"argus: {what} - {r['problems'][0][:60]}"
    elif r["problems"]:
        subject = f"argus: action needed - {r['problems'][0][:70]}"
    else:
        subject = "argus: broker check OK"
    if dry_run:
        print(f"\n[dry run] would send: {subject}")
        return 0 if r["healthy"] else 1
    try:
        send(settings, subject, render(r))
    except SystemExit as e:
        # report.send() reports a missing key or a Resend rejection by
        # SystemExit(message), i.e. exit status 1 - which the unit's
        # SuccessExitStatus=0 1 reads as "degraded, email sent". A failed alert
        # must not look like a delivered one, so it gets its own status (2),
        # which the unit does NOT whitelist and so shows as failed.
        print(f"\nALERT NOT SENT: {subject}\n{e}")
        return 2
    print(f"\nemail sent: {subject}")
    return 0 if r["healthy"] else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="daily broker health check")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-email", action="store_true",
                    help="send even when healthy (to test delivery)")
    a = ap.parse_args()
    raise SystemExit(run(dry_run=a.dry_run, force_email=a.force_email))


if __name__ == "__main__":
    main()
