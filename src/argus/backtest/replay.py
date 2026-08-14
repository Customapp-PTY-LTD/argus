"""Stage 3: replay harness — simulated prediction over real history.

Backfills this week's 1m candles from MetaApi, replays the SAME analyzer
the live bot uses over them (same settings, same thresholds), grades every
simulated opinion against what the market actually did next, then:

  - re-weights the evidence blend from thousands of graded samples
  - picks the strongest trade threshold from accuracy-by-conviction
  - seeds the playbook's SEPARATE backtest columns (bt_*) from simulated
    trades — simulated results never mix with the live, broker-verified
    record (percent returns, not dollars: a sim has no real fills)
  - records the run in the backtests table

Runs alongside the live pilot; the live record stays the ground truth.
Run: .venv/bin/python -m argus backtest --days 5
"""

import asyncio
import datetime
import json

from .. import pilot
from ..analysis import MIN_BARS, TrendAnalyzer, analyze_closes
from ..broker.metaapi_client import MetaApiBroker
from ..storage.supabase_client import SupabaseClient

SPREAD_ROUND_TRIP_PCT = 0.010   # flat cost assumption per trade, in percent
EXTEND_MIN_CONVICTION = 0.30    # mirror of the live trade manager
MAX_LIFETIME_FACTOR = 1.0       # kept in lockstep with runner: extensions off
THRESHOLD_BUCKETS = [0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
LEARN_FLOOR = 0.10


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


async def backfill(supabase: SupabaseClient, broker: MetaApiBroker,
                   instruments: list, days: int) -> int:
    """Page backwards through MetaApi's historical 1m candles until the
    cutoff, upserting into market_candles (duplicates ignored)."""
    cutoff = _utc_now() - datetime.timedelta(days=days)
    total = 0
    for symbol in instruments:
        start_time = None
        while True:
            candles = await broker._account.get_historical_candles(
                symbol, "1m", start_time, 1000)
            if not candles:
                break
            rows = []
            earliest = None
            for c in candles:
                t = c.get("time")
                if not hasattr(t, "isoformat"):
                    t = datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
                if earliest is None or t < earliest:
                    earliest = t
                rows.append({
                    "symbol": symbol, "timeframe": "1m", "time": t.isoformat(),
                    "open": c.get("open"), "high": c.get("high"),
                    "low": c.get("low"), "close": c.get("close"),
                    "tick_volume": c.get("tickVolume"),
                })
            for i in range(0, len(rows), 500):
                supabase.insert("market_candles", rows[i:i + 500],
                                on_conflict="symbol,timeframe,time")
            total += len(rows)
            if earliest is None or earliest <= cutoff.replace(tzinfo=earliest.tzinfo):
                break
            start_time = earliest - datetime.timedelta(minutes=1)
        print(f"  backfill {symbol}: history through "
              f"{earliest.isoformat() if earliest else '?'}")
    return total


def load_candles(supabase: SupabaseClient, symbol: str, days: int) -> list:
    """All 1m candles for the window, oldest first (cursor-paginated —
    PostgREST caps result pages)."""
    cutoff = (_utc_now() - datetime.timedelta(days=days)).isoformat()
    out, cursor = [], cutoff
    while True:
        rows = supabase.select(
            "market_candles",
            {"symbol": symbol, "timeframe": "1m", "time": f"gt.{cursor}"},
            "time,open,high,low,close", order="time.asc", limit=1000) or []
        out.extend(rows)
        if len(rows) < 1000:
            return out
        cursor = rows[-1]["time"]


def replay_symbol(candles: list, cfg: dict) -> dict:
    """Walk the week minute by minute exactly as the live analyzer would:
    emit opinions (min_opinion / cooldown / flip rules), grade each against
    the forward return over the horizon, and simulate the pilot lifecycle
    (entry above threshold, SL/TP intra-candle, horizon expiry with
    conviction extensions). Returns opinions, per-indicator samples, and
    simulated trades."""
    closes = [float(c["close"]) for c in candles]
    horizon = int(cfg["horizon_minutes"])
    cooldown = int(cfg["cooldown_minutes"])
    min_opinion = float(cfg["min_opinion"])
    threshold = float(cfg["_threshold"])
    sl_pct = float(cfg["_sl_pct"])
    tp_pct = float(cfg["_tp_pct"])

    opinions, samples, trades = [], [], []
    last_emit_i, last_score = None, None
    position = None

    for i in range(MIN_BARS, len(candles) - 1):
        window = closes[max(0, i - 119):i + 1]
        result = analyze_closes(window, cfg)
        score = result["score"]

        # ── manage the simulated position on this bar — FULL PARITY with
        # the live manager (runner._manage_pilot_trades): broker exits,
        # breakeven lock, velocity take, profit protect, flip cut,
        # time-decay take/cut, extensions, lifetime cap. The sim must test
        # the bot that actually trades (decision log 2026-08-13). ──
        if position is not None:
            bar = candles[i]
            lo, hi = float(bar["low"]), float(bar["high"])
            direction = 1 if position["side"] == "long" else -1
            exit_price, exit_kind = None, None
            if position["side"] == "long":
                if lo <= position["sl"]:
                    exit_price, exit_kind = position["sl"], "sl"
                elif hi >= position["tp"]:
                    exit_price, exit_kind = position["tp"], "tp"
            else:
                if hi >= position["sl"]:
                    exit_price, exit_kind = position["sl"], "sl"
                elif lo <= position["tp"]:
                    exit_price, exit_kind = position["tp"], "tp"

            if exit_price is None:
                profit_pct = ((closes[i] - position["entry"])
                              / position["entry"] * 100 * direction)
                position["peak"] = max(position.get("peak", 0.0), profit_pct)
                peak = position["peak"]
                elapsed = (i - position["entry_i"]) / horizon
                sd = score * direction   # conviction in the trade's direction

                # breakeven lock once meaningfully in profit
                if peak >= 0.2 * tp_pct:
                    be = position["entry"] * (1 + direction * 0.0002)
                    if (direction == 1 and position["sl"] < be) or \
                       (direction == -1 and position["sl"] > be):
                        position["sl"] = be

                if elapsed < 0.5 and profit_pct >= 0.50 * tp_pct:
                    exit_price, exit_kind = closes[i], "velocity"
                elif peak >= 0.2 * tp_pct and profit_pct <= peak * 0.65:
                    exit_price, exit_kind = closes[i], "protect"
                elif profit_pct < 0 and sd <= -EXTEND_MIN_CONVICTION:
                    exit_price, exit_kind = closes[i], "flipcut"
                elif elapsed >= 0.75 and profit_pct <= -(sl_pct / 2):
                    exit_price, exit_kind = closes[i], "decay-cut"
                elif elapsed >= 0.5 and profit_pct >= (tp_pct / 2):
                    exit_price, exit_kind = closes[i], "decay-take"
                elif i - position["entry_i"] >= position["allowed"]:
                    if (sd >= EXTEND_MIN_CONVICTION
                            and position["allowed"] < horizon * MAX_LIFETIME_FACTOR):
                        position["allowed"] += horizon
                    else:
                        exit_price, exit_kind = closes[i], "horizon"
            if exit_price is not None:
                raw = (exit_price - position["entry"]) / position["entry"] * 100
                if position["side"] == "short":
                    raw = -raw
                trades.append({
                    "setup_key": position["setup_key"],
                    "description": position["setup_desc"],
                    "return_pct": round(raw - SPREAD_ROUND_TRIP_PCT, 4),
                    "exit": exit_kind,
                })
                position = None

        # Strategy 2 (parity with live): trend-filtered RSI pullback speaks
        # when the blend is silent, sharing the same cooldown.
        from ..analysis import pullback_score
        ind_now = result["indicators"]
        pb_score = pullback_score(float(ind_now["ema_spread_pct"]),
                                  float(ind_now["rsi14"]))
        if abs(score) < min_opinion:
            if abs(pb_score) < min_opinion:
                continue
            if last_emit_i is not None and i - last_emit_i < cooldown:
                continue
            score = pb_score   # the pullback becomes this bar's signal
            last_emit_i, last_score = i, score
        else:
            # ── cooldown / flip, as maybe_emit does ──
            if last_emit_i is not None and i - last_emit_i < cooldown:
                flipped = (last_score > 0) != (score > 0)
                if not flipped and abs(score - last_score) < 0.30:
                    continue
            last_emit_i, last_score = i, score

        # grade the opinion against the actual forward return
        exit_i = min(i + horizon, len(closes) - 1)
        fwd = (closes[exit_i] - closes[i]) / closes[i] * 100
        correct = (score > 0 and fwd > 0) or (score < 0 and fwd < 0)
        opinions.append({"score": score, "fwd": fwd, "correct": correct})
        ind = result["indicators"]
        samples.append({k: ind[k] for k in
                        ("sig_trend", "sig_rsi", "sig_momentum", "sig_structure")}
                       | {"fwd": fwd})

        # ── pilot entry ──
        if position is None and abs(score) >= threshold:
            side = "long" if score > 0 else "short"
            entry = float(candles[i + 1]["open"])
            sl = entry * (1 - sl_pct / 100) if side == "long" else entry * (1 + sl_pct / 100)
            tp = entry * (1 + tp_pct / 100) if side == "long" else entry * (1 - tp_pct / 100)
            key, desc = pilot.setup_key(side, ind)
            position = {"side": side, "entry": entry, "entry_i": i + 1,
                        "sl": sl, "tp": tp, "allowed": horizon, "peak": 0.0,
                        "setup_key": key, "setup_desc": desc}

    return {"opinions": opinions, "samples": samples, "trades": trades}


def learn_from_replay(supabase, all_opinions, all_samples) -> tuple:
    """Same learning the live loops do, powered by the full replay sample:
    per-indicator hit rates → evidence weights (floored); accuracy by
    conviction bucket → strongest trade threshold. Both logged."""
    keys = {"sig_trend": "w_trend", "sig_rsi": "w_rsi",
            "sig_momentum": "w_momentum", "sig_structure": "w_structure"}
    hit = {}
    for sig_key, w_key in keys.items():
        marks = [(s[sig_key] > 0) == (s["fwd"] > 0)
                 for s in all_samples if abs(s[sig_key]) >= 0.1 and s["fwd"] != 0]
        hit[w_key] = (sum(marks) / len(marks), len(marks)) if len(marks) >= 30 else None

    known = {k: max(0.0, v[0] - 0.5) for k, v in hit.items() if v}
    new_weights = None
    if len(known) >= 3:
        total_edge = sum(known.values())
        if total_edge > 0:
            spread = 1.0 - len(known) * LEARN_FLOOR
            new_weights = {k: round(LEARN_FLOOR + spread * e / total_edge, 2)
                           for k, e in known.items()}
        else:
            new_weights = {k: round(1 / len(known), 2) for k in known}
        supabase.update("brain_settings", {"id": 1}, {
            **new_weights, "updated_at": _utc_now().isoformat()})

    # threshold: the lowest conviction bar whose opinions were right ≥55%
    # of the time; if none qualifies, the most accurate bar wins.
    by_bucket = {}
    for b in THRESHOLD_BUCKETS:
        strong = [o for o in all_opinions if abs(o["score"]) >= b]
        if len(strong) >= 20:
            by_bucket[b] = sum(1 for o in strong if o["correct"]) / len(strong)
    new_threshold = None
    if by_bucket:
        qualifying = [b for b, acc in by_bucket.items() if acc >= 0.55]
        new_threshold = (min(qualifying) if qualifying
                         else max(by_bucket, key=by_bucket.get))
        supabase.update("risk_settings", {"id": 1}, {
            "pilot_min_score": new_threshold,
            "updated_at": _utc_now().isoformat()})

    detail = (f"BACKTEST LEARN over {len(all_opinions)} simulated opinions: "
              + ", ".join(f"{k[2:]} right {v[0]:.0%} (n={v[1]})"
                          for k, v in hit.items() if v)
              + (f" → weights {new_weights}" if new_weights else "")
              + (f"; threshold → {new_threshold:.2f} "
                 f"(accuracy by bar: "
                 + ", ".join(f"{b:.2f}:{a:.0%}" for b, a in sorted(by_bucket.items()))
                 + ")" if new_threshold else ""))
    supabase.insert("decisions", {"instrument": "ALL", "action": "hold",
                                  "detail": detail})
    print("  " + detail)
    return new_weights, new_threshold, hit, by_bucket


def bank_playbook(supabase, trades: list) -> None:
    by_key = {}
    for t in trades:
        entry = by_key.setdefault(t["setup_key"], {
            "description": t["description"], "n": 0, "wins": 0, "ret": 0.0})
        entry["n"] += 1
        entry["wins"] += 1 if t["return_pct"] > 0 else 0
        entry["ret"] += t["return_pct"]
    for key, v in by_key.items():
        existing = supabase.select_one("playbook", {"setup_key": key}) or {}
        supabase.insert("playbook", {
            "setup_key": key,
            "description": existing.get("description") or v["description"],
            "trades": existing.get("trades") or 0,
            "wins": existing.get("wins") or 0,
            "total_pnl": existing.get("total_pnl") or 0,
            "bt_trades": v["n"],
            "bt_wins": v["wins"],
            "bt_return_pct": round(v["ret"], 3),
            "updated_at": _utc_now().isoformat(),
        }, on_conflict="setup_key", merge=True)


async def run(days: int = 5) -> None:
    from .. import config
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    rules = supabase.select_one("risk_settings", {"id": 1}) or {}
    instruments = rules.get("instruments") or []

    broker = MetaApiBroker(settings["metaapi"]["token"],
                           settings["metaapi"]["account_id"])
    await broker.connect()
    print(f"backfilling {days}d of 1m candles for {', '.join(instruments)}...")
    n = await backfill(supabase, broker, instruments, days)
    print(f"  {n} candles fetched (duplicates ignored)")

    analyzer = TrendAnalyzer(supabase)
    cfg = analyzer._settings()
    cfg["_threshold"] = float(rules.get("pilot_min_score") or 0.5)
    cfg["_sl_pct"] = float(rules.get("default_sl_pct") or 0.5)
    cfg["_tp_pct"] = float(rules.get("default_tp_pct") or 0.75)

    all_opinions, all_samples, all_trades = [], [], []
    for symbol in instruments:
        candles = load_candles(supabase, symbol, days)
        r = replay_symbol(candles, cfg)
        correct = sum(1 for o in r["opinions"] if o["correct"])
        wins = sum(1 for t in r["trades"] if t["return_pct"] > 0)
        print(f"  {symbol}: {len(candles)} bars → {len(r['opinions'])} opinions "
              f"({correct} correct), {len(r['trades'])} sim trades ({wins} wins)")
        all_opinions += r["opinions"]
        all_samples += r["samples"]
        all_trades += r["trades"]

    new_weights, new_threshold, hit, by_bucket = learn_from_replay(
        supabase, all_opinions, all_samples)
    bank_playbook(supabase, all_trades)

    total_ret = round(sum(t["return_pct"] for t in all_trades), 3)
    wins = sum(1 for t in all_trades if t["return_pct"] > 0)
    win_rate = round(wins / len(all_trades), 3) if all_trades else None
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for t in all_trades:
        equity += t["return_pct"]
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    acc = (sum(1 for o in all_opinions if o["correct"]) / len(all_opinions)
           if all_opinions else 0)
    verdict = ("edge" if total_ret > 0 and acc >= 0.55 else
               "weak edge" if total_ret > 0 else "no edge yet")
    supabase.insert("backtests", {
        "ref": f"replay-{_utc_now().strftime('%Y%m%d%H%M%S')}",
        "label": "Stage 3 replay: simulated prediction over this week's 1m candles",
        "period": f"last {days} days",
        "instruments": instruments,
        "config": json.dumps({
            "horizon_minutes": cfg["horizon_minutes"],
            "min_opinion": cfg["min_opinion"],
            "threshold_at_entry": cfg["_threshold"],
            "spread_round_trip_pct": SPREAD_ROUND_TRIP_PCT,
            "note": "no time-decay early exits in sim; SL-first on ambiguous bars",
        }),
        "trades": len(all_trades),
        "win_rate": win_rate,
        "total_return": total_ret,
        "max_drawdown": round(max_dd, 3),
        "verdict": verdict,
        "note": (f"{len(all_opinions)} opinions, accuracy {acc:.0%}; "
                 f"weights {'updated' if new_weights else 'unchanged'}, "
                 f"threshold {'→ %.2f' % new_threshold if new_threshold else 'unchanged'}"),
    })
    print(f"\nreplay done: {len(all_trades)} sim trades, win rate "
          f"{win_rate}, net {total_ret:+.2f}% (max dd {max_dd:.2f}%), "
          f"opinion accuracy {acc:.0%} → verdict: {verdict}")
