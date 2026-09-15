"""Deep strategy review: Claude Fable 5.1 at max effort over the full record.

This is not the per-session critic (critic_review.py). This is the
once-in-a-while question: *what would make this system profitable, if
anything can*. It gets a far richer evidence pack, the most capable model,
and effort=max, and it writes a markdown report rather than table rows.

The evidence pack includes the thing every previous analysis lacked:
per-trade MFE/MAE (maximum favourable / adverse excursion), reconstructed
from the 1m candle series over each trade's actual holding window. Without
it nobody can distinguish "the target was unreachable" from "the target
was reached and we exited early" - two failures with opposite fixes. The
session critic explicitly named this as the gap it could not close.

Run:  python -m argus deep-review [--days N]
"""

import argparse
import datetime
import json
import os
import pathlib
import statistics

from . import config
from .storage.supabase_client import SupabaseClient

MODEL = "claude-fable-5-1"
FALLBACK = "claude-opus-4-8"


def _parse(ts):
    return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))


def _excursions(candles: list, trade: dict) -> dict | None:
    """Best and worst the trade ever was, in points and in R (multiples of
    the distance to its own stop). R is the unit that matters: MFE of 2.0R
    with a 1.5R target means the target was reachable and something else
    closed the trade."""
    try:
        opened, entry = _parse(trade["opened_at"]), float(trade["entry"])
    except (KeyError, TypeError, ValueError):
        return None
    closed = _parse(trade["closed_at"]) if trade.get("closed_at") else None
    if closed is None:
        return None
    window = [c for c in candles if opened <= _parse(c["time"]) <= closed]
    if not window:
        return None
    direction = 1 if trade["side"] == "long" else -1
    highs = [float(c["high"]) for c in window]
    lows = [float(c["low"]) for c in window]
    best = (max(highs) - entry) if direction == 1 else (entry - min(lows))
    worst = (min(lows) - entry) if direction == 1 else (entry - max(highs))
    risk = abs(entry - float(trade["sl"])) if trade.get("sl") else None
    reward = abs(float(trade["tp"]) - entry) if trade.get("tp") else None
    out = {"mfe_pts": round(best, 2), "mae_pts": round(worst, 2),
           "bars": len(window)}
    if risk:
        out["mfe_R"] = round(best / risk, 2)
        out["mae_R"] = round(worst / risk, 2)
        out["target_R"] = round(reward / risk, 2) if reward else None
    return out


def _latest_validation():
    """The permutation / score-null / rolling-fold run, if one exists.
    This is the evidence that outranks everything else in the pack."""
    d = pathlib.Path(__file__).resolve().parents[2] / "control" / "reports"
    runs = sorted(d.glob("validation-*.json"))
    if not runs:
        return None
    return json.loads(runs[-1].read_text())


def build_evidence(supabase: SupabaseClient, days: int) -> dict:
    since = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(days=days))
    trades = supabase.select(
        "trades", {"origin": "bot", "opened_at": f"gte.{since.isoformat()}"},
        "instrument,side,lots,entry,exit,sl,tp,pnl,hold_hours,close_reason,"
        "opened_at,closed_at,reason,setup_key", order="opened_at.asc") or []

    # 1m candles once per symbol, paged past the 1000-row ceiling.
    symbols = sorted({t["instrument"] for t in trades})
    candles = {
        s: supabase.select_all(
            "market_candles", {"symbol": s, "timeframe": "1m",
                               "time": f"gte.{since.isoformat()}"},
            "time,high,low,close", order="time.asc", limit=40000) or []
        for s in symbols
    }

    enriched, with_mfe = [], []
    for t in trades:
        row = dict(t)
        ex = _excursions(candles.get(t["instrument"], []), t)
        if ex:
            row["excursion"] = ex
            with_mfe.append(row)
        enriched.append(row)

    def _summarise(rows):
        if not rows:
            return None
        mfe = [r["excursion"]["mfe_R"] for r in rows
               if r["excursion"].get("mfe_R") is not None]
        mae = [r["excursion"]["mae_R"] for r in rows
               if r["excursion"].get("mae_R") is not None]
        wins = [r for r in rows if (r.get("pnl") or 0) > 0]
        return {
            "n": len(rows),
            "win_rate": round(len(wins) / len(rows), 3),
            "net_pnl": round(sum(float(r.get("pnl") or 0) for r in rows), 2),
            "median_MFE_R": round(statistics.median(mfe), 2) if mfe else None,
            "median_MAE_R": round(statistics.median(mae), 2) if mae else None,
            "pct_reaching_1R": round(sum(1 for v in mfe if v >= 1.0)
                                     / len(mfe), 3) if mfe else None,
            "pct_reaching_2R": round(sum(1 for v in mfe if v >= 2.0)
                                     / len(mfe), 3) if mfe else None,
            "pct_reaching_3R": round(sum(1 for v in mfe if v >= 3.0)
                                     / len(mfe), 3) if mfe else None,
        }

    by_instrument = {}
    for s in symbols:
        by_instrument[s] = _summarise([r for r in with_mfe
                                       if r["instrument"] == s])

    # Every sweep configuration that survived walk-forward.
    sweeps = supabase.select(
        "backtests", {}, "ran_at,label,trades,win_rate,total_return,verdict,config",
        order="total_return.desc", limit=25) or []

    snaps = supabase.select_all(
        "account_snapshots", {"at": f"gte.{since.isoformat()}"},
        "at,equity", order="at.asc", limit=5000) or []
    # thin the curve - shape matters, not every tick
    curve = snaps[:: max(1, len(snaps) // 200)] if snaps else []

    return {
        "window_days": days,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "risk_settings": supabase.select_one("risk_settings", {"id": 1}) or {},
        "brain_settings": supabase.select_one("brain_settings", {"id": 1}) or {},
        "excursion_summary_by_instrument": by_instrument,
        "excursion_summary_overall": _summarise(with_mfe),
        "trades": enriched,
        "walk_forward_sweep_results": sweeps,
        "equity_curve": curve,
        "validation": _latest_validation(),
        "layer1_vetoes": supabase.select(
            "reviews", {"layer": "pretrade", "at": f"gte.{since.isoformat()}"},
            "at,severity,check_name,instrument,finding",
            order="at.desc", limit=60) or [],
    }


BRIEF = """You are analysing a real automated trading system that is
losing money, for the engineer who owns it. He is frustrated, he has been
at this for weeks, and he wants to know whether this can be made
profitable and exactly how. Give him your best thinking, not reassurance.

WHAT THIS SYSTEM IS
A technical analyzer scores four pieces of evidence (EMA trend, RSI,
momentum/ROC, and structure = where price sits in its recent range) into a
composite score in [-1, +1] per instrument. A "pilot" opens a DEMO trade
when |score| clears a threshold, with a broker-side stop and target. A
manager may exit early on time-decay and profit-protection rules. Three
instruments: US30m (Dow CFD), US500m (S&P), USTECm (Nasdaq). Account is
~R9,000 ZAR, minimum lot sizes, so position size is near the floor.

DEFECTS ALREADY FOUND AND FIXED - do not re-derive these, build on them:
1. brain_state (the live opinion) was FROZEN from 2026-08-13 to
   2026-09-09 at a single score. 610 of the record's trades were fired off
   that one fossil value and are worthless as evidence of skill. Cause:
   the analyzer starved of bars returned early, BEFORE its state write,
   because a PostgREST query silently truncated at 1000 rows. Fixed.
2. Exit geometry was inverted - a 27pt stop against an 18pt target.
3. Timescale mismatch: the analyzer reads 1h bars x 120 = 5 DAYS of
   trend, while the holding horizon was 60 MINUTES. A walk-forward sweep
   (6,831 configs, 70/30) found the only out-of-sample edge at a 720m
   horizon on 1h bars. That config was adopted on 2026-09-11.
4. The analyzer is NOT sign-broken: fed a synthetic uptrend it returns
   +0.99, a downtrend -0.99, a random walk +0.52. It is symmetric.

THE EVIDENCE YOU HAVE THAT NOBODY HAS HAD BEFORE
Per-trade MFE/MAE - maximum favourable and adverse excursion over each
trade's actual holding window, reconstructed from 1m candles, expressed in
points and in R (multiples of that trade's own stop distance). This is the
data that separates "the move never came" from "the move came and we
exited before it". Those have opposite fixes. Use it hard.

THE VALIDATION RESULT - read this before anything else
The evidence pack contains a `validation` block with three tests the
earlier sweep never ran:

  PERMUTATION NULL. The real hourly returns were SHUFFLED - same
  distribution, same volatility, same fat tails, only the order destroyed,
  and with it every trend and every momentum run. The live config was then
  replayed on the shuffled series, 120 times. A momentum strategy must die
  on that data.

  SCORE NULL. What |score| the analyzer emits on those shuffled series,
  versus the 0.65 threshold it trades on.

  ROLLING WALK-FORWARD. Eight sequential folds instead of the sweep's
  single 70/30 split.

Interpret these yourself from the numbers. Do not soften them, and do not
assume the earlier sweep's "+18.2% out-of-sample edge" survives them - the
two cannot both be right, and part of your job is to say which is wrong
and why.

WHAT I WANT FROM YOU

1. Is there an edge here at all? Distinguish the entry signal's predictive
   value from the exit machinery's ability to harvest it. MFE distribution
   is the tool: if trades routinely reach 2R before being closed for less,
   the entries work and the exits are the problem. If MFE rarely reaches
   1R, the entries do not work and no exit tuning saves it.
2. The single highest-leverage change, with the number to set it to, and
   what you expect it to do. Then the second and third.
3. What to STOP doing. Cutting losses is worth as much as finding edge.
4. Position sizing and instrument selection: the account is small and
   near minimum lots, so per-instrument risk is wildly uneven. Is trading
   three correlated US indices simply three bets on one thing?
5. Anything in this record that suggests the system should be abandoned or
   fundamentally re-thought rather than tuned. Say so if you see it.
6. CONFIG, CORNER BY CORNER. Go through the live configuration surface -
   every field in risk_settings and brain_settings - and for each: keep,
   change (to what), or delete. Flag any field that is dead, contradicts
   another, or cannot matter given the validation result.
7. IF A FULL REBUILD IS WARRANTED, specify it: what signal, what data,
   what test would have to pass before it is allowed to trade, and what it
   would cost in time. The operator wants profitability quickly; if that
   is not available, say what IS available and on what timeline. Do not
   invent an edge to be encouraging - an honest "stop" is worth more than
   a hopeful plan.

RULES
- Quote the numbers you are reasoning from. Compute what you need.
- Separate correlation from causation out loud. Hold time is an OUTCOME of
  the exit rules, not an input - do not read it as a cause.
- Be explicit about sample size and which conclusions would not survive a
  bigger one. Trades from the frozen-brain era measure a constant.
- Do not pad. One finding that changes a decision beats five true ones.
- If the honest answer is "this cannot be made profitable on this
  evidence", say that, and say what evidence would change your mind.

Write markdown. Lead with the verdict."""


def run(days: int = 10) -> str:
    import anthropic

    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    print(f"building evidence pack ({days}d, reconstructing MFE/MAE)...")
    evidence = build_evidence(supabase, days)
    summary = evidence["excursion_summary_overall"]
    print(f"  {len(evidence['trades'])} trades, "
          f"{summary['n'] if summary else 0} with excursions reconstructed")
    print(f"  {len(evidence['walk_forward_sweep_results'])} sweep configs")

    key = (os.environ.get("ANTHROPIC_API_KEY")
           or (settings.get("anthropic") or {}).get("api_key") or "")
    if not key:
        raise SystemExit("No Anthropic API key (ANTHROPIC_API_KEY or "
                         "[anthropic] api_key in config/settings.toml).")
    # Fable at effort=max thinks for a long time before the first token,
    # and the SDK's 10-minute default read timeout fires while the stream
    # is still silent. An hour is not generous here, it is necessary.
    client = anthropic.Anthropic(api_key=key, timeout=3600.0, max_retries=1)

    payload = json.dumps(evidence, indent=1, default=str)
    print(f"  payload {len(payload):,} chars — calling {MODEL} at effort=max "
          f"(this takes a while; thinking is always on for Fable)\n")

    out_dir = pathlib.Path(__file__).resolve().parents[2] / "control" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    partial = out_dir / "deep-review-partial.md"

    chunks = []
    with client.beta.messages.stream(
        model=MODEL,
        # 128K is Fable's ceiling and it is needed, not generous: at
        # effort=max the first run spent all 64,000 output tokens on
        # thinking and hit the cap before writing one visible token.
        # Thinking and answer share this budget.
        max_tokens=128000,
        output_config={"effort": "max"},
        thinking={"type": "adaptive", "display": "summarized"},
        betas=["server-side-fallback-2026-06-01"],
        fallbacks=[{"model": FALLBACK}],
        system=[{"type": "text", "text": BRIEF,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": payload}],
    ) as stream:
        for text in stream.text_stream:
            chunks.append(text)
            print(text, end="", flush=True)
            partial.write_text("".join(chunks))   # survive a late failure
        final = stream.get_final_message()

    report = "".join(chunks)
    if final.stop_reason == "max_tokens" and not report.strip():
        raise SystemExit(
            f"\nhit max_tokens ({final.usage.output_tokens}) with no visible "
            f"output — the whole budget went to thinking. Raise max_tokens "
            f"or drop effort.")
    if final.stop_reason == "refusal":
        raise SystemExit(f"\nrefused: {final.stop_details}")

    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    path = out_dir / f"deep-review-{stamp}.md"
    path.write_text(report)

    u = final.usage
    print(f"\n\n--- {path}")
    print(f"--- model {final.model} | in {u.input_tokens} "
          f"(cache read {u.cache_read_input_tokens}) | out {u.output_tokens}")

    supabase.insert("reviews", {
        "layer": "session", "severity": "info",
        "check_name": "deep_review",
        "finding": f"Deep strategy review by {final.model}: {path.name}",
        "evidence": {"report": str(path), "window_days": days,
                     "trades": len(evidence["trades"]),
                     "output_tokens": u.output_tokens},
    })
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="Deep strategy review (Fable 5.1)")
    ap.add_argument("--days", type=int, default=10)
    run(days=ap.parse_args().days)


if __name__ == "__main__":
    main()
