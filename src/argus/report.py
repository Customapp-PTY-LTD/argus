"""Daily email report, sent through Resend.

Everything the operator currently has to ask for - equity, the day's
trades, what the guards did, what the critic refused and why, how much
drawdown room is left - in one mail at a fixed time, so the state of the
bot is a thing that arrives rather than a thing you chase.

Config (config/settings.toml, gitignored):

    [resend]
    api_key = "re_..."              # or the RESEND_API_KEY env var
    from_email = "argus@yourdomain.co.za"
    to_email = "you@example.com"

`from_email` must be on a domain verified in your Resend account. Until
you verify one, Resend's sandbox sender `onboarding@resend.dev` works and
can only deliver to the address that owns the Resend account.

Run:  python -m argus daily-report            # send
      python -m argus daily-report --dry-run  # print, send nothing
"""

import argparse
import datetime
import json
import os
import urllib.error
import urllib.request

from . import config, money
from .storage.supabase_client import SupabaseClient

RESEND_URL = "https://api.resend.com/emails"
USER_AGENT = "argus/1.0 (+https://argus.customapp.co.za)"


def _money(v, dp=2):
    try:
        return f"R{float(v):,.{dp}f}"
    except (TypeError, ValueError):
        return "—"


def _per_point(row) -> str:
    """What a point is worth for this trade - the owner reads rands per
    point, not lots (user, 2026-10-28)."""
    v = row.get("rpp")
    return "&mdash;" if v is None else f"{_money(v)}/pt"


def _points(row) -> float | None:
    """Points the trade moved in its own favour: exit - entry for a long,
    entry - exit for a short. None while it is open or a number is missing."""
    try:
        entry, exit_ = float(row["entry"]), float(row["exit"])
    except (KeyError, TypeError, ValueError):
        return None
    return (exit_ - entry) * (1 if row.get("side") == "long" else -1)


def _pts(v) -> str:
    """A signed point count (ASCII plus/hyphen, like the rand figures), or a
    dash when there is none."""
    return "&mdash;" if v is None else f"{v:+,.2f}"


def _attempt_failure(detail: str) -> str:
    """The plain-English reason a logged "PILOT attempt ..." row failed."""
    low = detail.lower()
    if "price not found" in low:
        return "no live price from the broker"
    if "timed out" in low:
        return "timed out at the broker"
    return "failed at the broker"


def gather(supabase: SupabaseClient) -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    today = now.date().isoformat()
    since = f"{today}T00:00:00+00:00"

    status = supabase.select_one("bot_status", {"id": 1}) or {}
    rules = supabase.select_one("risk_settings", {"id": 1}) or {}
    brain = supabase.select("brain_state", columns="symbol,score,at") or []

    trades = supabase.select(
        "trades", {"origin": "bot", "opened_at": f"gte.{since}"},
        "instrument,side,lots,entry,exit,pnl,hold_hours,opened_at,closed_at",
        order="opened_at.asc") or []
    open_rows = supabase.select(
        "trades", {"closed_at": None, "origin": "bot"},
        "instrument,side,lots,entry,pnl,opened_at") or []
    # Rands per point, measured from closed trades, for every row shown.
    factors = money.load_factors(supabase)
    for row in trades + open_rows:
        row["rpp"] = money.rand_per_point(
            row.get("lots"), row.get("instrument"), factors)

    snaps = supabase.select(
        "account_snapshots", {"at": f"gte.{since}"}, "at,equity",
        order="at.asc", limit=1000) or []
    latest = supabase.select("account_snapshots", {}, "at,equity",
                             order="at.desc", limit=1) or []
    equity = float(latest[0]["equity"]) if latest else None
    day_open = float(snaps[0]["equity"]) if snaps else equity

    guards = supabase.select(
        "decisions", {"at": f"gte.{since}"}, "at,instrument,action,detail",
        order="at.asc", limit=100) or []
    guards = [g for g in guards
              if (g.get("detail") or "").startswith(("DAY GUARD", "DAY TARGET",
                                                     "ACCOUNT BRAKE"))]
    vetoes = supabase.select(
        "reviews", {"layer": "pretrade", "at": f"gte.{since}"},
        "check_name,severity,finding", limit=200) or []
    veto_counts = {}
    for v in vetoes:
        key = (v["check_name"], v["severity"])
        veto_counts[key] = veto_counts.get(key, 0) + 1

    # Attempts that never reached the critic: the broker refused or timed out
    # (decisions rows the runner writes as "PILOT attempt ..."). The critic
    # section used to say "no entry was attempted" while 480 of these piled
    # up between 2026-12-14 and 12-21 (quote stream down, no trade since 20 Nov).
    attempt_rows = supabase.select(
        "decisions", {"at": f"gte.{since}", "detail": "like.PILOT attempt*"},
        "detail", limit=1000) or []
    failed_attempts = {}
    for row in attempt_rows:
        label = _attempt_failure(row.get("detail") or "")
        failed_attempts[label] = failed_attempts.get(label, 0) + 1

    peak = float(rules.get("equity_peak") or 0) or None
    dd_pct = ((peak - equity) / peak * 100) if peak and equity else None
    dd_limit = float(rules.get("max_drawdown_pct") or 0)
    halt_at = peak * (1 - dd_limit / 100) if peak and dd_limit else None

    realized = sum(float(t["pnl"] or 0) for t in trades if t.get("closed_at"))
    # Points per trade, and the day's net over the closed ones (None when no
    # trade has closed, so the email shows nothing rather than a false zero).
    for t in trades:
        t["pts"] = _points(t)
    closed_pts = [t["pts"] for t in trades
                  if t.get("closed_at") and t["pts"] is not None]
    points_today = round(sum(closed_pts), 2) if closed_pts else None
    hb = status.get("last_heartbeat")
    hb_age = None
    if hb:
        try:
            hb_age = (now - datetime.datetime.fromisoformat(
                str(hb).replace("Z", "+00:00"))).total_seconds()
        except ValueError:
            pass

    return {
        "date": today, "generated_at": now.isoformat(),
        "state": status.get("state"), "heartbeat_age_s": hb_age,
        "broker_connected": status.get("broker_connected"),
        "trading_enabled": (not rules.get("kill_switch")
                            and rules.get("pilot_enabled")),
        "equity": equity, "day_open_equity": day_open,
        "day_change": (equity - day_open) if equity and day_open else None,
        "realized_today": round(realized, 2),
        "points_today": points_today,
        "equity_peak": peak, "drawdown_pct": dd_pct,
        "drawdown_limit_pct": dd_limit, "halt_at": halt_at,
        "trades": trades, "open_positions": open_rows,
        "guards": guards, "veto_counts": veto_counts,
        "failed_attempts": failed_attempts,
        "brain": brain,
        "config": {
            "instruments": rules.get("instruments"),
            "pilot_min_score": rules.get("pilot_min_score"),
            "max_trades_per_day": rules.get("max_trades_per_day"),
            "max_daily_loss": rules.get("max_daily_loss"),
            "lot_multiplier": rules.get("lot_multiplier"),
            "manager_exits": rules.get("manager_exits"),
            "point_exits": rules.get("point_exits"),
        },
    }


STANDING_CONTEXT = """Standing facts about this system, established by
testing and not up for rediscovery each day:

- The entry signal has NO demonstrated edge. Replayed on 120 shuffled
  copies of the real hourly returns, 81 of the 120 shuffles BEAT it
  (p = 0.68); the real result sits at the 32nd percentile of noise.
- Pure noise clears the 0.65 conviction threshold 44% of the time, so a
  score of -0.85 is not strong evidence of anything.
- Across 39,270 bar-observations no component (trend, RSI, momentum,
  structure) is monotone against forward return. The composite is weakly
  ANTI-predictive.
- The only real effect in the data is upward drift, ~+0.05% per 12h. The
  book has been ~96% short, so it has been betting against it.
- Six other signal families were tested against their own permutation
  nulls, Bonferroni-corrected. None survived.
- Four literature-backed daily candidates (TSMOM 3m/12m, vol-regime,
  200d trend) all failed the gate: indistinguishable from random entry,
  and beaten by buy-and-hold.
- The account is a R9,000 demo. Expected edge, if any existed, is single
  digit rand per trade.

The operator knows all of this. He is running the system anyway, as his
decision. Do not re-litigate it and do not moralise."""

ANALYST_BRIEF = """You write the one-paragraph daily read at the bottom of
an automated trading report, for the engineer who owns the system.

Your job is to say what today actually means, and nothing else. Rules:

- A quiet day is a quiet day. If nothing happened, say so in a sentence
  and stop. Do not manufacture insight from noise.
- One losing trade is not a trend. Do not attribute meaning to a single
  outcome, and say plainly when a number is too small to read.
- Flag only what is genuinely new: an operational fault (stale heartbeat,
  broker down, a guard that fired), a config value that contradicts
  another, a drawdown approaching its limit, or a pattern that is new
  relative to the standing facts.
- Never predict the market. Never suggest a trade. Never speculate about
  direction.
- Plain declarative sentences. No markdown, no bullet characters, no
  emoji, no exclamation marks, no motivational tone.
- On changes: propose one only when today's data demands it. An empty
  list is the normal, correct answer on an ordinary day. Re-tuning a
  threshold, weight, stop or horizon is NOT a change worth proposing -
  that whole parameter space has been searched and found to be noise.
  Operational faults, contradictory config, and risk limits that no
  longer match the account ARE worth proposing."""


def analyse(d: dict, settings: dict):
    """A short honest read on the day, written by Claude. Returns None on
    any failure - the report must send with or without it."""
    key = (os.environ.get("ANTHROPIC_API_KEY")
           or (settings.get("anthropic") or {}).get("api_key") or "")
    if not key:
        return None
    try:
        import anthropic
        from pydantic import BaseModel, Field

        class Read(BaseModel):
            headline: str = Field(
                description="one sentence, under 90 characters, what today was")
            note: str = Field(
                description="two to four plain sentences. what happened, what "
                            "it does and does not mean. empty string if there "
                            "is genuinely nothing to add beyond the headline")
            watch: str = Field(
                description="the one thing worth checking tomorrow, or empty "
                            "string if nothing warrants it")
            changes: list[str] = Field(
                default_factory=list,
                description="concrete configuration changes today's data "
                            "actually warrants. Each entry names the field and "
                            "the value, e.g. 'max_trades_per_day 3 -> 1' or "
                            "'equity_peak is stale, reset to 8798.06', and "
                            "gives the reason in the same line. EMPTY LIST is "
                            "the normal case - only propose a change when the "
                            "day's data demands it, never to seem useful, and "
                            "never a change that merely re-tunes a signal "
                            "already shown to have no edge.")

        payload = {k: v for k, v in d.items() if k != "generated_at"}
        # veto_counts is keyed by (check_name, severity) for the renderer,
        # and json.dumps refuses tuple keys — which silently skipped this
        # whole analysis on every send until 2026-09-28. Flatten it here.
        payload["veto_counts"] = {f"{name} ({sev})": n for (name, sev), n
                                  in d["veto_counts"].items()}
        client = anthropic.Anthropic(api_key=key, timeout=180.0, max_retries=1)
        r = client.messages.parse(
            model="claude-opus-5",
            max_tokens=4000,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            system=[{"type": "text",
                     "text": ANALYST_BRIEF + "\n\n" + STANDING_CONTEXT,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user",
                       "content": "Today's report data:\n\n"
                                  + json.dumps(payload, indent=1, default=str)}],
            output_format=Read,
        )
        return r.parsed_output
    except Exception as e:                      # never block the email
        print(f"  (analysis skipped: {type(e).__name__}: {e})")
        return None


def render_html(d: dict) -> str:
    """Editorial layout on the portal's own palette (admin-portal/css/main.css):
    warm marble ground, hairline rules, ochre mono eyebrows, square corners
    throughout. Tables and inline styles only - mail clients drop <style>
    blocks, flexbox and grid."""
    INK      = "#f6f4ee"   # --ag-ink, warm marble page ground
    PANEL    = "#ffffff"   # --ag-panel
    PANEL2   = "#f0ede4"   # --ag-panel-2
    BORDER   = "#ded9cb"   # --ag-border
    SOFT     = "#e9e5d9"   # --ag-border-soft
    TEXT     = "#1e222b"   # --ag-text
    ACCENT   = "#9a6d10"   # --ag-accent, brass
    MUTED    = "#676455"   # --phoenix-secondary
    UP       = "#177a4d"   # --phoenix-success
    DOWN     = "#c03d3d"   # --phoenix-danger
    INFO     = "#2563b8"   # --phoenix-info
    DISPLAY  = ("'Space Grotesk','Segoe UI',system-ui,-apple-system,"
                "Helvetica,Arial,sans-serif")
    MONO     = ("'IBM Plex Mono',ui-monospace,'SF Mono',Menlo,Consolas,"
                "monospace")

    chg = d["day_change"] or 0
    chg_col = UP if chg > 0 else DOWN if chg < 0 else MUTED
    # The day's net points, beside "realized" in the header (nothing when no
    # trade has closed).
    points_hdr = (f" &nbsp;&middot;&nbsp; {_pts(d['points_today'])} points"
                  if d.get("points_today") is not None else "")

    def eyebrow(text, greek=""):
        g = (f"<span style=\"color:{MUTED}\"> &middot; {greek}</span>"
             if greek else "")
        return (f"<div style=\"font-family:{MONO};font-size:10px;"
                f"letter-spacing:.2em;text-transform:uppercase;color:{ACCENT};"
                f"margin:0 0 10px\">{text}{g}</div>")

    def rule(space_above=30):
        return (f"<div style=\"border-top:1px solid {SOFT};"
                f"margin:{space_above}px 0 0\"></div>")

    def section(label, greek, inner, first=False):
        return (f"<tr><td style=\"padding:{'26' if first else '30'}px 34px 0\">"
                f"{'' if first else rule(0)}"
                f"<div style=\"height:22px\"></div>{eyebrow(label, greek)}"
                f"{inner}</td></tr>")

    def quiet(msg):
        return (f"<p style=\"margin:0;font-family:{DISPLAY};font-size:14px;"
                f"color:{MUTED};font-style:italic\">{msg}</p>")

    # ── trades ──────────────────────────────────────────────────────
    if d["trades"]:
        hdr = "".join(
            f"<th align=\"{'left' if h in ('instrument', 'side') else 'right'}\" "
            f"style=\"padding:0 0 7px;font-family:{MONO};font-size:9.5px;"
            f"letter-spacing:.14em;text-transform:uppercase;color:{MUTED};"
            f"font-weight:400;border-bottom:1px solid {BORDER}\">{h}</th>"
            for h in ("instrument", "side", "per point", "entry", "exit", "points",
                      "p&l", "held"))
        rows = ""
        for t in d["trades"]:
            pnl = t.get("pnl")
            c = UP if (pnl or 0) > 0 else DOWN if (pnl or 0) < 0 else MUTED
            pts = t.get("pts")
            pc = UP if (pts or 0) > 0 else DOWN if (pts or 0) < 0 else MUTED
            held = (f"{round(float(t['hold_hours']) * 60)}m"
                    if t.get("hold_hours") else "&mdash;")
            cell = (f"padding:11px 0;border-bottom:1px solid {SOFT};"
                    f"font-family:{MONO};font-size:12.5px;color:{TEXT}")
            rows += (
                f"<tr>"
                f"<td style=\"{cell};font-family:{DISPLAY};font-weight:600;"
                f"font-size:13.5px\">{t['instrument']}</td>"
                f"<td style=\"{cell};color:{MUTED};font-size:11.5px;"
                f"letter-spacing:.1em;text-transform:uppercase\">{t['side']}</td>"
                f"<td align=\"right\" style=\"{cell};color:{MUTED}\">{_per_point(t)}</td>"
                f"<td align=\"right\" style=\"{cell}\">{t.get('entry')}</td>"
                f"<td align=\"right\" style=\"{cell}\">{t.get('exit') or '&mdash;'}</td>"
                f"<td align=\"right\" style=\"{cell};color:{pc}\">{_pts(pts)}</td>"
                f"<td align=\"right\" style=\"{cell};color:{c};font-weight:600\">"
                f"{_money(pnl)}</td>"
                f"<td align=\"right\" style=\"{cell};color:{MUTED}\">{held}</td>"
                f"</tr>")
        # The day's net, under the table: points over the closed trades and the
        # realized P&L (the same figure the header shows).
        if d.get("points_today") is not None:
            tp = d["points_today"]
            tc = UP if tp > 0 else DOWN if tp < 0 else MUTED
            rc = (UP if (d["realized_today"] or 0) > 0
                  else DOWN if (d["realized_today"] or 0) < 0 else MUTED)
            tot = (f"padding:11px 0 0;font-family:{MONO};font-size:12.5px;"
                   f"font-weight:600;border-top:1px solid {BORDER}")
            rows += (
                f"<tr>"
                f"<td colspan=\"5\" style=\"{tot};color:{MUTED};font-size:11.5px;"
                f"letter-spacing:.1em;text-transform:uppercase\">net</td>"
                f"<td align=\"right\" style=\"{tot};color:{tc}\">{_pts(tp)}</td>"
                f"<td align=\"right\" style=\"{tot};color:{rc}\">"
                f"{_money(d['realized_today'])}</td>"
                f"<td style=\"{tot}\"></td>"
                f"</tr>")
        trades_html = (f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
                       f"width=\"100%\" style=\"border-collapse:collapse\">"
                       f"<tr>{hdr}</tr>{rows}</table>")
    else:
        trades_html = quiet("No trades today.")

    # ── open positions ──────────────────────────────────────────────
    if d["open_positions"]:
        open_html = "".join(
            f"<div style=\"font-family:{DISPLAY};font-size:14px;color:{TEXT};"
            f"padding:9px 0;border-bottom:1px solid {SOFT}\">"
            f"<b>{o['instrument']}</b> "
            f"<span style=\"color:{MUTED}\">{o['side']} {_per_point(o)} @ "
            f"{o['entry']}</span> &nbsp;"
            f"<span style=\"font-family:{MONO};font-size:12.5px;"
            f"color:{UP if (o.get('pnl') or 0) > 0 else DOWN}\">"
            f"{_money(o.get('pnl'))}</span></div>"
            for o in d["open_positions"])
    else:
        open_html = quiet("None.")

    # ── guards ──────────────────────────────────────────────────────
    if d["guards"]:
        guards_html = "".join(
            f"<div style=\"font-family:{DISPLAY};font-size:13px;line-height:1.65;"
            f"color:{TEXT};padding:10px 0 10px 14px;"
            f"border-left:2px solid {ACCENT};margin-bottom:8px\">"
            f"{g['detail'][:240]}</div>" for g in d["guards"])
    else:
        guards_html = quiet("None fired.")

    # ── critic ──────────────────────────────────────────────────────
    failed_html = ""
    if d.get("failed_attempts"):
        total = sum(d["failed_attempts"].values())
        failed_html = (
            f"<div style=\"font-family:{DISPLAY};font-size:13.5px;color:{TEXT};"
            f"padding:8px 0;border-bottom:1px solid {SOFT}\">"
            f"<span style=\"font-family:{MONO};font-size:11px;"
            f"letter-spacing:.1em;text-transform:uppercase;color:{DOWN}\">"
            f"broker failed</span>&nbsp;&nbsp;"
            f"{total} entr{'y' if total == 1 else 'ies'} never reached the critic: "
            + "; ".join(f"{label} &times;{n}" for label, n in
                        sorted(d["failed_attempts"].items(), key=lambda x: -x[1]))
            + "</div>")
    if d["veto_counts"]:
        critic_html = failed_html + "".join(
            f"<div style=\"font-family:{DISPLAY};font-size:13.5px;color:{TEXT};"
            f"padding:8px 0;border-bottom:1px solid {SOFT}\">"
            f"<span style=\"font-family:{MONO};font-size:11px;"
            f"letter-spacing:.1em;text-transform:uppercase;"
            f"color:{DOWN if sev == 'block' else ACCENT}\">{sev}</span>"
            f"&nbsp;&nbsp;{name}"
            f"<span style=\"float:right;font-family:{MONO};color:{MUTED}\">"
            f"&times;{n}</span></div>"
            for (name, sev), n in sorted(d["veto_counts"].items(),
                                         key=lambda x: -x[1]))
    elif failed_html:
        critic_html = failed_html
    else:
        critic_html = quiet("Nothing refused &mdash; no entry was attempted.")

    # ── conviction ──────────────────────────────────────────────────
    threshold = float(d["config"].get("pilot_min_score") or 0.65)
    conv_rows = ""
    for b in sorted(d["brain"], key=lambda x: x["symbol"]):
        sc = float(b["score"])
        live = abs(sc) >= threshold
        col = (UP if sc > 0 else DOWN) if live else MUTED
        conv_rows += (
            f"<tr>"
            f"<td style=\"padding:9px 0;border-bottom:1px solid {SOFT};"
            f"font-family:{DISPLAY};font-size:13.5px;font-weight:600;"
            f"color:{TEXT}\">{b['symbol']}</td>"
            f"<td align=\"right\" style=\"padding:9px 0;"
            f"border-bottom:1px solid {SOFT};font-family:{MONO};"
            f"font-size:13px;color:{col};"
            f"font-weight:{'600' if live else '400'}\">{sc:+.3f}"
            f"{'' if live else f'<span style=&quot;color:{MUTED}&quot;> below bar</span>'}"
            f"</td></tr>")
    conv_html = (f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
                 f"width=\"100%\" style=\"border-collapse:collapse\">"
                 f"{conv_rows}</table>"
                 f"<div style=\"font-family:{MONO};font-size:10.5px;"
                 f"color:{MUTED};padding-top:10px\">"
                 f"trades above &plusmn;{threshold:g}</div>")

    # The config block is deliberately NOT rendered - it is noise in a daily
    # read. gather() still collects it and the analyst still sees it, so a
    # contradictory setting still gets caught; it just isn't printed.

    # ── status line ─────────────────────────────────────────────────
    stale = (d["heartbeat_age_s"] or 0) > 300
    bits = ["trading live" if d["trading_enabled"] else "TRADING OFF",
            str(d.get("state") or "?"),
            f"heartbeat {int(d['heartbeat_age_s'] or 0)}s"
            if stale else "healthy"]
    if not d.get("broker_connected"):
        bits.append("BROKER DOWN")
    status = " &middot; ".join(bits)
    status_col = DOWN if (stale or not d["trading_enabled"]) else MUTED

    read = d.get("analysis")
    if read is not None:
        body = ""
        if getattr(read, "note", ""):
            body += (f"<p style=\"margin:12px 0 0;font-family:{DISPLAY};"
                     f"font-size:14px;line-height:1.72;color:{TEXT}\">"
                     f"{read.note}</p>")
        if getattr(read, "changes", None):
            items = "".join(
                f"<div style=\"font-family:{DISPLAY};font-size:13.5px;"
                f"line-height:1.6;color:{TEXT};padding:9px 0;"
                f"border-bottom:1px solid {SOFT}\">{c}</div>"
                for c in read.changes)
            body += (f"<div style=\"margin-top:18px\">"
                     f"<div style=\"font-family:{MONO};font-size:10px;"
                     f"letter-spacing:.14em;text-transform:uppercase;"
                     f"color:{DOWN};padding-bottom:4px\">"
                     f"changes recommended</div>{items}</div>")
        if getattr(read, "watch", ""):
            body += (f"<p style=\"margin:14px 0 0;padding-left:14px;"
                     f"border-left:2px solid {ACCENT};font-family:{DISPLAY};"
                     f"font-size:13px;line-height:1.65;color:{MUTED}\">"
                     f"<span style=\"font-family:{MONO};font-size:10px;"
                     f"letter-spacing:.14em;text-transform:uppercase;"
                     f"color:{ACCENT}\">watch</span><br>{read.watch}</p>")
        analysis_block = section(
            "analysis", "&#923;&#927;&#915;&#927;&#931;",
            f"<p style=\"margin:0;font-family:{DISPLAY};font-size:17px;"
            f"line-height:1.5;color:{TEXT};font-weight:600;"
            f"letter-spacing:-.01em\">{read.headline}</p>{body}"
            f"<div style=\"font-family:{MONO};font-size:9.5px;"
            f"letter-spacing:.12em;text-transform:uppercase;color:{MUTED};"
            f"padding-top:16px\">written by claude opus 5</div>")
    else:
        analysis_block = ""

    dd = d["drawdown_pct"]
    dd_line = (f"Drawdown {dd:.2f} per cent of a {d['drawdown_limit_pct']:.0f} "
               f"per cent limit. Halts at {_money(d['halt_at'])}."
               if dd is not None else "")

    return f"""<div style="margin:0;padding:32px 14px;background:{INK}">
<table role="presentation" cellpadding=0 cellspacing=0 width="100%"
 style="max-width:620px;margin:0 auto;background:{PANEL};
 border:1px solid {BORDER}">

 <tr><td style="padding:34px 34px 0">
  {eyebrow("daily report", "&#919;&#924;&#917;&#929;&#913;")}
  <div style="font-family:{DISPLAY};font-size:30px;font-weight:700;
   letter-spacing:-.02em;color:{TEXT};line-height:1.1">argus</div>
  <div style="font-family:{DISPLAY};font-size:14px;color:{MUTED};
   margin-top:5px">Thursday {d['date']}</div>
  <div style="font-family:{MONO};font-size:10.5px;letter-spacing:.12em;
   text-transform:uppercase;color:{status_col};margin-top:12px">{status}</div>
  {rule(24)}
 </td></tr>

 <tr><td style="padding:26px 34px 0">
  {eyebrow("equity")}
  <div style="font-family:{DISPLAY};font-size:42px;font-weight:700;
   letter-spacing:-.03em;color:{TEXT};line-height:1">{_money(d['equity'])}</div>
  <div style="font-family:{DISPLAY};font-size:15px;color:{chg_col};
   margin-top:8px">{'+' if chg >= 0 else '&minus;'}{_money(abs(chg))} today
   <span style="color:{MUTED}">&nbsp;&middot;&nbsp; realized
   {_money(d['realized_today'])}{points_hdr}</span></div>
  <div style="font-family:{DISPLAY};font-size:12.5px;color:{MUTED};
   margin-top:12px;line-height:1.6">{dd_line}</div>
 </td></tr>

 {section(f"trades &mdash; {len(d['trades'])}", "", trades_html)}
 {section("open positions", "", open_html)}
 {section("guards", "&#934;&#933;&#923;&#913;&#922;&#919;", guards_html)}
 {section("critic", "&#922;&#929;&#921;&#932;&#919;&#931;", critic_html)}
 {section("conviction", "", conv_html)}

 {analysis_block}

 <tr><td style="padding:30px 34px 32px">
  {rule(0)}
  <div style="font-family:{MONO};font-size:10px;letter-spacing:.08em;
   color:{MUTED};line-height:1.9;padding-top:16px">
   GENERATED {d['generated_at'][:19]}Z<br>
   DEMO ACCOUNT &middot; PAPER MONEY &middot;
   {', '.join(d['config'].get('instruments') or ['—'])}
   &middot; MAX {d['config'].get('max_trades_per_day')}/DAY<br>
   PYTHON -M ARGUS DAILY-REPORT
  </div>
 </td></tr>
</table></div>"""

def send(settings: dict, subject: str, html: str) -> dict:
    cfg = settings.get("resend") or {}
    key = os.environ.get("RESEND_API_KEY") or cfg.get("api_key") or ""
    to = os.environ.get("ARGUS_REPORT_TO") or cfg.get("to_email") or ""
    sender = cfg.get("from_email") or "onboarding@resend.dev"
    if not key:
        raise SystemExit(
            "No Resend key. Set RESEND_API_KEY, or [resend] api_key in "
            "config/settings.toml (gitignored).")
    if not to:
        raise SystemExit("No recipient. Set [resend] to_email.")

    body = json.dumps({"from": sender, "to": [to],
                       "subject": subject, "html": html}).encode()
    # A real User-Agent is required, not optional: Cloudflare sits in front
    # of the Resend API and rejects urllib's default "Python-urllib/3.x"
    # signature with a bare `error code: 1010` that looks like an API error
    # but never reaches Resend at all.
    req = urllib.request.Request(
        RESEND_URL, data=body, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Resend rejected the send: HTTP {e.code} "
                         f"{e.read().decode()[:300]}") from e


def run(dry_run: bool = False, no_ai: bool = False) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    d = gather(supabase)
    if not no_ai:
        d["analysis"] = analyse(d, settings)
    html = render_html(d)
    chg = d["day_change"] or 0
    subject = (f"argus {d['date']} — {_money(d['equity'])} "
               f"({'+' if chg >= 0 else ''}{_money(chg)}, "
               f"{len(d['trades'])} trades)")

    if dry_run:
        print(subject)
        pts = d.get("points_today")
        print(f"\nequity {_money(d['equity'])} | day {_money(chg)} | "
              f"realized {_money(d['realized_today'])}"
              f"{'' if pts is None else f' | points {pts:+,.2f}'}")
        print(f"trades {len(d['trades'])} | open {len(d['open_positions'])} | "
              f"guards {len(d['guards'])} | vetoes {sum(d['veto_counts'].values())}")
        print(f"drawdown {d['drawdown_pct']:.2f}% of "
              f"{d['drawdown_limit_pct']:.0f}%" if d["drawdown_pct"] is not None
              else "drawdown —")
        r = d.get("analysis")
        if r is not None:
            print(f"\n— {r.headline}")
            if r.note:
                print(f"  {r.note}")
            for c in getattr(r, "changes", []) or []:
                print(f"  CHANGE: {c}")
            if r.watch:
                print(f"  WATCH: {r.watch}")
        print(f"\n(dry run — nothing sent; {len(html)} bytes of HTML)")
        return d
    res = send(settings, subject, html)
    print(f"sent: {res.get('id', res)}")
    return d


def main() -> None:
    ap = argparse.ArgumentParser(description="Daily email report via Resend")
    ap.add_argument("--dry-run", action="store_true",
                    help="render and print, send nothing")
    ap.add_argument("--no-ai", action="store_true",
                    help="skip the Claude written read")
    a = ap.parse_args()
    run(dry_run=a.dry_run, no_ai=a.no_ai)


if __name__ == "__main__":
    main()
