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

from . import config
from .storage.supabase_client import SupabaseClient

RESEND_URL = "https://api.resend.com/emails"
USER_AGENT = "argus/1.0 (+https://argus.customapp.co.za)"


def _money(v, dp=2):
    try:
        return f"R{float(v):,.{dp}f}"
    except (TypeError, ValueError):
        return "—"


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

    peak = float(rules.get("equity_peak") or 0) or None
    dd_pct = ((peak - equity) / peak * 100) if peak and equity else None
    dd_limit = float(rules.get("max_drawdown_pct") or 0)
    halt_at = peak * (1 - dd_limit / 100) if peak and dd_limit else None

    realized = sum(float(t["pnl"] or 0) for t in trades if t.get("closed_at"))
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
        "equity_peak": peak, "drawdown_pct": dd_pct,
        "drawdown_limit_pct": dd_limit, "halt_at": halt_at,
        "trades": trades, "open_positions": open_rows,
        "guards": guards, "veto_counts": veto_counts,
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


def render_html(d: dict) -> str:
    """Table-based, inline-styled, 640px. Mail clients drop <style> blocks,
    flexbox and grid, so layout is tables and every rule is inline."""
    INK, MUTED, LINE = "#0f172a", "#64748b", "#e2e8f0"
    UP, DOWN, PAPER = "#0f7b4f", "#b91c1c", "#f8fafc"
    ACCENT = "#1e293b"
    FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
            "Helvetica,Arial,sans-serif")
    MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"

    chg = d["day_change"] or 0
    chg_col = UP if chg > 0 else DOWN if chg < 0 else MUTED
    sign = "+" if chg >= 0 else "−"

    def pill(text, bg, fg):
        return (f"<span style=\"display:inline-block;padding:3px 9px;"
                f"border-radius:999px;background:{bg};color:{fg};"
                f"font-size:11px;font-weight:600;letter-spacing:.3px;"
                f"font-family:{FONT}\">{text}</span>")

    def section(title, inner):
        return (f"<tr><td style=\"padding:26px 28px 0\">"
                f"<div style=\"font-size:11px;font-weight:700;color:{MUTED};"
                f"letter-spacing:1.2px;text-transform:uppercase;"
                f"border-bottom:1px solid {LINE};padding-bottom:7px;"
                f"margin-bottom:12px;font-family:{FONT}\">{title}</div>"
                f"{inner}</td></tr>")

    def empty(msg):
        return (f"<p style=\"margin:0;color:{MUTED};font-size:13px;"
                f"font-style:italic;font-family:{FONT}\">{msg}</p>")

    # ── status pills ────────────────────────────────────────────────
    stale = (d["heartbeat_age_s"] or 0) > 300
    pills = pill("TRADING LIVE", "#dcfce7", "#14532d") if d["trading_enabled"] \
        else pill("TRADING OFF", "#fee2e2", "#7f1d1d")
    pills += " " + (pill(f"HEARTBEAT {int(d['heartbeat_age_s'] or 0)}s",
                         "#fee2e2", "#7f1d1d") if stale
                    else pill("HEALTHY", "#e0f2fe", "#075985"))
    if not d.get("broker_connected"):
        pills += " " + pill("BROKER DOWN", "#fee2e2", "#7f1d1d")

    # ── drawdown bar ────────────────────────────────────────────────
    dd = d["drawdown_pct"]
    if dd is not None and d["drawdown_limit_pct"]:
        frac = max(0.0, min(1.0, dd / d["drawdown_limit_pct"]))
        filled = int(round(frac * 100))
        bar_col = DOWN if frac > 0.75 else "#d97706" if frac > 0.4 else UP
        bar = (f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
               f"width=\"100%\" style=\"margin:12px 0 4px\"><tr>"
               f"<td width=\"{filled}%\" style=\"height:6px;"
               f"background:{bar_col};border-radius:3px 0 0 3px;"
               f"font-size:0;line-height:0\">&nbsp;</td>"
               f"<td width=\"{100 - filled}%\" style=\"height:6px;"
               f"background:{LINE};border-radius:0 3px 3px 0;"
               f"font-size:0;line-height:0\">&nbsp;</td></tr></table>"
               f"<div style=\"font-size:12px;color:{MUTED};"
               f"font-family:{FONT}\">drawdown <b style=\"color:{INK}\">"
               f"{dd:.2f}%</b> of {d['drawdown_limit_pct']:.0f}% "
               f"· halts at {_money(d['halt_at'])}</div>")
    else:
        bar = ""

    # ── trades ──────────────────────────────────────────────────────
    if d["trades"]:
        rows = ""
        for n, t in enumerate(d["trades"]):
            pnl = t.get("pnl")
            c = UP if (pnl or 0) > 0 else DOWN if (pnl or 0) < 0 else MUTED
            held = (f"{round(float(t['hold_hours']) * 60)}m"
                    if t.get("hold_hours") else "—")
            bg = "#ffffff" if n % 2 == 0 else PAPER
            side_col = "#1d4ed8" if t["side"] == "long" else "#9333ea"
            rows += (
                f"<tr style=\"background:{bg}\">"
                f"<td style=\"padding:9px 10px;font-size:13px;font-weight:600;"
                f"color:{INK}\">{t['instrument']}</td>"
                f"<td style=\"padding:9px 10px;font-size:12px;"
                f"color:{side_col};font-weight:600;text-transform:uppercase\">"
                f"{t['side']}</td>"
                f"<td align=\"right\" style=\"padding:9px 10px;font-size:12px;"
                f"color:{MUTED};font-family:{MONO}\">{t['lots']}</td>"
                f"<td align=\"right\" style=\"padding:9px 10px;font-size:12px;"
                f"color:{MUTED};font-family:{MONO}\">{t.get('entry')}</td>"
                f"<td align=\"right\" style=\"padding:9px 10px;font-size:12px;"
                f"color:{MUTED};font-family:{MONO}\">{t.get('exit') or '—'}</td>"
                f"<td align=\"right\" style=\"padding:9px 10px;font-size:13px;"
                f"font-weight:700;color:{c};font-family:{MONO}\">"
                f"{_money(pnl)}</td>"
                f"<td align=\"right\" style=\"padding:9px 10px;font-size:12px;"
                f"color:{MUTED}\">{held}</td></tr>")
        hdr = "".join(
            f"<th align=\"{'right' if h not in ('instrument', 'side') else 'left'}\" "
            f"style=\"padding:0 10px 8px;font-size:10px;color:{MUTED};"
            f"letter-spacing:.6px;text-transform:uppercase;font-weight:600;"
            f"border-bottom:1px solid {LINE}\">{h}</th>"
            for h in ("instrument", "side", "lots", "entry", "exit", "p&l", "held"))
        trades_html = (
            f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
            f"width=\"100%\" style=\"border-collapse:collapse;"
            f"font-family:{FONT}\"><tr>{hdr}</tr>{rows}</table>")
    else:
        trades_html = empty("No trades today.")

    # ── open positions ──────────────────────────────────────────────
    if d["open_positions"]:
        items = ""
        for o in d["open_positions"]:
            f_pnl = o.get("pnl")
            c = UP if (f_pnl or 0) > 0 else DOWN if (f_pnl or 0) < 0 else MUTED
            items += (f"<div style=\"padding:9px 12px;background:{PAPER};"
                      f"border-left:3px solid {c};border-radius:0 5px 5px 0;"
                      f"margin-bottom:6px;font-size:13px;font-family:{FONT};"
                      f"color:{INK}\"><b>{o['instrument']}</b> "
                      f"{o['side']} {o['lots']} @ {o['entry']} "
                      f"<span style=\"color:{c};font-weight:700\">"
                      f"{_money(f_pnl)}</span></div>")
        open_html = items
    else:
        open_html = empty("Nothing open.")

    # ── guards ──────────────────────────────────────────────────────
    if d["guards"]:
        guards_html = "".join(
            f"<div style=\"padding:10px 12px;background:#fef3c7;"
            f"border-left:3px solid #d97706;border-radius:0 5px 5px 0;"
            f"margin-bottom:6px;font-size:12px;line-height:1.5;"
            f"font-family:{FONT};color:#78350f\">{g['detail'][:240]}</div>"
            for g in d["guards"])
    else:
        guards_html = empty("No guard fired.")

    # ── critic ──────────────────────────────────────────────────────
    if d["veto_counts"]:
        chips = ""
        for (name, sev), n in sorted(d["veto_counts"].items(),
                                     key=lambda x: -x[1]):
            bg, fg = (("#fee2e2", "#7f1d1d") if sev == "block"
                      else ("#fef3c7", "#78350f"))
            chips += (f"<span style=\"display:inline-block;margin:0 6px 6px 0;"
                      f"padding:5px 10px;border-radius:6px;background:{bg};"
                      f"color:{fg};font-size:12px;font-family:{FONT}\">"
                      f"{name} <b>&times;{n}</b></span>")
        critic_html = chips
    else:
        critic_html = empty("Nothing refused — no entry was attempted.")

    # ── conviction ──────────────────────────────────────────────────
    bar_rows = ""
    threshold = float(d["config"].get("pilot_min_score") or 0.65)
    for b in sorted(d["brain"], key=lambda x: x["symbol"]):
        sc = float(b["score"])
        mag = min(100, int(abs(sc) * 100))
        live = abs(sc) >= threshold
        col = (UP if sc > 0 else DOWN) if live else MUTED
        bar_rows += (
            f"<tr><td style=\"padding:5px 0;font-size:13px;font-weight:600;"
            f"color:{INK};width:80px;font-family:{FONT}\">{b['symbol']}</td>"
            f"<td style=\"padding:5px 8px;width:100%\">"
            f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
            f"width=\"100%\"><tr>"
            f"<td width=\"{mag}%\" style=\"height:5px;background:{col};"
            f"border-radius:3px;font-size:0;line-height:0\">&nbsp;</td>"
            f"<td width=\"{100 - mag}%\" style=\"height:5px;"
            f"background:{LINE};border-radius:3px;font-size:0;"
            f"line-height:0\">&nbsp;</td></tr></table></td>"
            f"<td align=\"right\" style=\"padding:5px 0;font-size:13px;"
            f"font-weight:700;color:{col};font-family:{MONO};width:60px\">"
            f"{sc:+.2f}</td></tr>")
    conv_html = (f"<table role=\"presentation\" cellpadding=0 cellspacing=0 "
                 f"width=\"100%\">{bar_rows}</table>"
                 f"<div style=\"font-size:11px;color:{MUTED};margin-top:8px;"
                 f"font-family:{FONT}\">trades above &plusmn;{threshold:g}"
                 f"</div>")

    cfg_html = (f"<pre style=\"margin:0;padding:12px 14px;background:{ACCENT};"
                f"color:#cbd5e1;border-radius:7px;font-size:11px;"
                f"line-height:1.6;font-family:{MONO};overflow-x:auto;"
                f"white-space:pre-wrap\">"
                f"{json.dumps(d['config'], indent=1, default=str)}</pre>")

    return f"""<div style="margin:0;padding:24px 12px;background:#eef2f6">
<table role="presentation" cellpadding=0 cellspacing=0 width="100%"
 style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;
 overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,.12)">

 <tr><td style="background:{ACCENT};padding:22px 28px">
   <div style="font-size:19px;font-weight:700;color:#ffffff;
    letter-spacing:-.3px;font-family:{FONT}">argus</div>
   <div style="font-size:12px;color:#94a3b8;margin-top:2px;
    font-family:{FONT}">daily report · {d['date']}</div>
 </td></tr>

 <tr><td style="padding:18px 28px 0">{pills}</td></tr>

 <tr><td style="padding:16px 28px 0">
  <table role="presentation" cellpadding=0 cellspacing=0 width="100%"
   style="background:{PAPER};border:1px solid {LINE};border-radius:10px">
   <tr><td style="padding:18px 20px">
    <div style="font-size:11px;color:{MUTED};letter-spacing:1px;
     text-transform:uppercase;font-weight:600;font-family:{FONT}">equity</div>
    <div style="font-size:34px;font-weight:700;color:{INK};
     letter-spacing:-1px;margin:4px 0 2px;font-family:{FONT}">
     {_money(d['equity'])}</div>
    <div style="font-size:14px;font-weight:600;color:{chg_col};
     font-family:{FONT}">{sign}{_money(abs(chg))} today
     <span style="color:{MUTED};font-weight:400">· realized
     {_money(d['realized_today'])}</span></div>
    {bar}
   </td></tr></table>
 </td></tr>

 {section(f"Trades ({len(d['trades'])})", trades_html)}
 {section("Open positions", open_html)}
 {section("Guards", guards_html)}
 {section("Critic", critic_html)}
 {section("Conviction", conv_html)}
 {section("Config", cfg_html)}

 <tr><td style="padding:22px 28px 26px">
  <div style="border-top:1px solid {LINE};padding-top:14px;font-size:11px;
   color:{MUTED};line-height:1.6;font-family:{FONT}">
   generated {d['generated_at'][:19]}Z · demo account, paper money<br>
   <span style="color:#94a3b8">python -m argus daily-report</span>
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


def run(dry_run: bool = False) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    d = gather(supabase)
    html = render_html(d)
    chg = d["day_change"] or 0
    subject = (f"argus {d['date']} — {_money(d['equity'])} "
               f"({'+' if chg >= 0 else ''}{_money(chg)}, "
               f"{len(d['trades'])} trades)")

    if dry_run:
        print(subject)
        print(f"\nequity {_money(d['equity'])} | day {_money(chg)} | "
              f"realized {_money(d['realized_today'])}")
        print(f"trades {len(d['trades'])} | open {len(d['open_positions'])} | "
              f"guards {len(d['guards'])} | vetoes {sum(d['veto_counts'].values())}")
        print(f"drawdown {d['drawdown_pct']:.2f}% of "
              f"{d['drawdown_limit_pct']:.0f}%" if d["drawdown_pct"] is not None
              else "drawdown —")
        print(f"\n(dry run — nothing sent; {len(html)} bytes of HTML)")
        return d
    res = send(settings, subject, html)
    print(f"sent: {res.get('id', res)}")
    return d


def main() -> None:
    ap = argparse.ArgumentParser(description="Daily email report via Resend")
    ap.add_argument("--dry-run", action="store_true",
                    help="render and print, send nothing")
    run(dry_run=ap.parse_args().dry_run)


if __name__ == "__main__":
    main()
