"""Stage 6: the weekly review — the week's record, written up honestly.

Compiles the last 7 days into control/reports/weekly-<date>.md: trades and
their outcomes, learning events, playbook movement, prediction accuracy,
equity path. The review is the first half of the retraining ritual; the
sweep (re-backtest before deployment) is the second.

Run: .venv/bin/python scripts/weekly_review.py   (or via week_ritual.sh)
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

settings = config.load()
sb = SupabaseClient(settings["supabase"]["url"],
                    settings["supabase"]["service_role_key"])
now = datetime.datetime.now(datetime.timezone.utc)
since = (now - datetime.timedelta(days=7)).isoformat()

trades = sb.select("trades", {"origin": "bot", "closed_at": f"gte.{since}"},
                   "instrument,side,pnl,hold_hours,setup_key,reason",
                   order="closed_at.asc", limit=500) or []
wins = [t for t in trades if float(t.get("pnl") or 0) > 0]
net = sum(float(t.get("pnl") or 0) for t in trades)
gross_w = sum(float(t["pnl"]) for t in wins)
gross_l = abs(sum(float(t["pnl"]) for t in trades
                  if float(t.get("pnl") or 0) < 0))
holds = [float(t["hold_hours"]) for t in trades if t.get("hold_hours")]

sigs = sb.select("signals", {"outcome_at": f"gte.{since}"},
                 "kind,outcome_correct", limit=2000) or []
def acc(kind):
    graded = [s for s in sigs if s["kind"] == kind]
    ok = sum(1 for s in graded if s.get("outcome_correct"))
    return (ok, len(graded))

learn = sb.select(
    "decisions", {"at": f"gte.{since}", "action": "hold"},
    "at,detail", order="at.asc", limit=200) or []
learn = [d for d in learn if any(k in (d.get("detail") or "") for k in
         ("SELF-TUNE", "LEARN", "SWEEP", "TUNE:", "PLAYBOOK RESET",
          "PROFIT LOCK"))]

snaps = sb.select("account_snapshots", {"at": f"gte.{since}"},
                  "at,equity", order="at.asc", limit=1) or []
snap_end = sb.select("account_snapshots", {}, "at,equity",
                     order="at.desc", limit=1) or []
book = sb.select("playbook", {}, "description,trades,wins,total_pnl",
                 order="trades.desc", limit=12) or []

stamp = now.strftime("%Y-%m-%d")
t_acc, n_acc = acc("technical"), acc("news")
lines = [
    f"# Weekly review — week ending {stamp}",
    "",
    "## The record",
    f"- Closed trades: {len(trades)} ({len(wins)}W / {len(trades)-len(wins)}L)",
    f"- Net: {net:+.2f} USD · payoff ratio "
    f"{(gross_w/gross_l):.2f}x" if gross_l else f"- Net: {net:+.2f} USD",
    f"- Avg hold: {sum(holds)/len(holds):.1f}h" if holds else "- Avg hold: —",
    f"- Equity: {snaps[0]['equity'] if snaps else '?'} → "
    f"{snap_end[0]['equity'] if snap_end else '?'}",
    "",
    "## Prediction accuracy (graded this week)",
    f"- Chart opinions: {t_acc[0]}/{t_acc[1]}"
    + (f" ({t_acc[0]/t_acc[1]:.0%})" if t_acc[1] else ""),
    f"- News headlines: {n_acc[0]}/{n_acc[1]}"
    + (f" ({n_acc[0]/n_acc[1]:.0%})" if n_acc[1] else ""),
    (lambda h: f"- Human exit calls: {h[0]}/{h[1]}"
     + (f" ({h[0]/h[1]:.0%})" if h[1] else " (none this week)"))(acc("human_exit")),
]

# Human close reasons AND the bot's own exit rules, scored by category:
# whatever keeps grading well keeps its place; whatever doesn't, goes.
def scorecard(kind, raw_key, title):
    rows_ = sb.select("signals", {"kind": kind, "outcome_at": f"gte.{since}"},
                      "raw,outcome_correct", limit=300) or []
    by = {}
    for s in rows_:
        r = ((s.get("raw") or {}).get(raw_key) or "unspecified").split(":")[0]
        agg = by.setdefault(r, [0, 0])
        agg[1] += 1
        agg[0] += 1 if s.get("outcome_correct") else 0
    out = []
    if by:
        out += ["", f"## {title}"]
        out += [f"- {r}: {ok}/{n}" + (f" ({ok/n:.0%})" if n else "")
                for r, (ok, n) in sorted(by.items(), key=lambda kv: -kv[1][1])]
    return out

lines += scorecard("human_exit", "reason", "Your close reasons, graded")
lines += scorecard("exit_rule", "rule", "The bot's exit rules, graded")
lines += [
    "",
    "## What argus changed about itself",
]
lines += [f"- {d['at'][:16]}  {d['detail'][:180]}" for d in learn] or ["- nothing"]
lines += ["", "## Playbook standings"]
lines += [f"- {b['description']}: {b['wins']}W/{int(b['trades'])-int(b['wins'])}L "
          f"({float(b['total_pnl']):+.2f})" for b in book if int(b["trades"])] or ["- no live pages yet"]
lines += ["", "_Second half of the ritual: the sweep retrains on the full "
          "archive and only walk-forward survivors deploy. Demo only._"]

out = Path("control/reports") / f"weekly-{stamp}.md"
out.write_text("\n".join(lines))
sb.insert("decisions", {
    "instrument": "ALL", "action": "hold",
    "detail": (f"WEEKLY REVIEW ({stamp}): {len(trades)} closed, "
               f"{len(wins)}W/{len(trades)-len(wins)}L, net {net:+.2f}; "
               f"chart accuracy {t_acc[0]}/{t_acc[1]}, news {n_acc[0]}/{n_acc[1]}. "
               f"Report: control/reports/weekly-{stamp}.md. Retraining sweep follows.")})
print(f"review written: {out}")
