"""Does the edge survive a real statistical test, or is it a selection artifact?

The overnight sweep scored 6,831 configurations against ONE 70/30 split and
stamped everything above a threshold "out-of-sample edge". That is a label,
not a test: with 6,831 draws, the best result is expected to look good by
chance alone, and the deep review (2026-09-14) flagged it.

Three tests here, in order of how much they can hurt:

1. PERMUTATION NULL - the decisive one. Shuffle the real bar-to-bar returns.
   The return distribution, volatility and fat tails are preserved exactly;
   only the ORDER is destroyed, and with it every trend, every momentum
   run, every piece of serial correlation. A momentum strategy must die on
   shuffled data. If the adopted config earns the same on shuffled returns
   as on real ones, it is harvesting the return distribution (or a bug),
   not market structure, and no amount of tuning will help.

2. SCORE NULL - what does the analyzer say about noise? If |score| clears
   the trade threshold on a large share of random walks, the threshold sits
   inside the null distribution and "strong conviction" means nothing.

3. ROLLING WALK-FORWARD, non-overlapping - K sequential folds instead of
   one split, so config stability over time is visible rather than assumed.
   Trades are forced non-overlapping so each is one independent observation;
   the sweep counted overlapping positions as separate trades, which
   inflates n and shrinks apparent confidence intervals.

Run:  python -m argus validate [--sims N] [--folds K]
"""

import argparse
import datetime
import json
import pathlib
import random
import statistics

from .. import config
from ..analysis import analyze_closes
from ..storage.supabase_client import SupabaseClient
from .replay import replay_symbol
from .sweep import load_candles_tf

SYMBOLS = ["US500m", "US30m", "USTECm"]
BARS_PER = 60          # 1h bars
HORIZON_BARS = 12      # 720 minutes


def adopted_cfg(supabase) -> dict:
    """The configuration actually live right now - the thing under test."""
    brain = supabase.select_one("brain_settings", {"id": 1}) or {}
    rules = supabase.select_one("risk_settings", {"id": 1}) or {}
    return {
        "min_opinion": float(brain.get("min_opinion") or 0.35),
        "horizon_minutes": HORIZON_BARS,     # replay counts in BARS
        "cooldown_minutes": HORIZON_BARS,    # non-overlapping
        "w_trend": float(brain.get("w_trend") or 0.25),
        "w_rsi": float(brain.get("w_rsi") or 0.25),
        "w_momentum": float(brain.get("w_momentum") or 0.40),
        "w_structure": float(brain.get("w_structure") or 0.10),
        "_threshold": float(rules.get("pilot_min_score") or 0.65),
        "_sl_pct": 0.68,   # 52 pts on a ~7,630 S&P
        "_tp_pct": 1.02,   # 78 pts
    }


def _shuffled(candles: list, rng: random.Random) -> list:
    """Same returns, same distribution, same fat tails - random order.
    Rebuilt as OHLC around each new close so the replay sees a well-formed
    series; intrabar range is scaled from the original bar."""
    closes = [float(c["close"]) for c in candles]
    rets = [closes[i] / closes[i - 1] for i in range(1, len(closes))]
    rng.shuffle(rets)
    spans = [(float(c["high"]) - float(c["low"])) / float(c["close"])
             for c in candles]
    out, price = [], closes[0]
    for i, r in enumerate(rets):
        prev = price
        price = price * r
        span = spans[i % len(spans)] * price
        hi = max(prev, price) + span * 0.25
        lo = min(prev, price) - span * 0.25
        out.append({"time": candles[i]["time"], "open": prev, "high": hi,
                    "low": lo, "close": price})
    return out


def _net(candles: list, cfg: dict) -> tuple:
    r = replay_symbol(candles, cfg)
    trades = r["trades"]
    if not trades:
        return 0.0, 0, None
    wins = sum(1 for t in trades if t["return_pct"] > 0)
    return (round(sum(t["return_pct"] for t in trades), 3),
            len(trades), round(wins / len(trades), 4))


def permutation_test(candles_by_symbol: dict, cfg: dict, sims: int,
                     seed: int = 11) -> dict:
    rng = random.Random(seed)
    real_net = real_trades = 0
    real_wins = []
    for sym, candles in candles_by_symbol.items():
        net, n, wr = _net(candles, cfg)
        real_net += net
        real_trades += n
        if wr is not None:
            real_wins.append((wr, n))

    null_nets = []
    for i in range(sims):
        total = 0.0
        for sym, candles in candles_by_symbol.items():
            total += _net(_shuffled(candles, rng), cfg)[0]
        null_nets.append(total)
        if (i + 1) % 25 == 0:
            print(f"    permutation {i + 1}/{sims}", flush=True)

    beat = sum(1 for v in null_nets if v >= real_net)
    wr_overall = (round(sum(w * n for w, n in real_wins)
                        / sum(n for _, n in real_wins), 4)
                  if real_wins else None)
    return {
        "real_net_pct": round(real_net, 3),
        "real_trades": real_trades,
        "real_win_rate": wr_overall,
        "null_sims": sims,
        "null_mean_net_pct": round(statistics.fmean(null_nets), 3),
        "null_stdev": round(statistics.pstdev(null_nets), 3) if sims > 1 else None,
        "null_p95": round(sorted(null_nets)[int(sims * 0.95)], 3),
        "null_max": round(max(null_nets), 3),
        "n_null_beating_real": beat,
        "p_value": round((beat + 1) / (sims + 1), 4),
        "interpretation": (
            "real result is INSIDE the noise distribution - no evidence of edge"
            if (beat + 1) / (sims + 1) > 0.10 else
            "real result beats shuffled returns - consistent with real "
            "serial structure"),
    }


def score_null(candles_by_symbol: dict, cfg: dict, sims: int,
               threshold: float, seed: int = 23) -> dict:
    """What |score| does the analyzer produce on pure noise?"""
    rng = random.Random(seed)
    scores = []
    for sym, candles in candles_by_symbol.items():
        for _ in range(max(1, sims // len(candles_by_symbol))):
            shuf = _shuffled(candles, rng)
            closes = [c["close"] for c in shuf]
            for start in range(0, max(1, len(closes) - 120), 120):
                window = closes[start:start + 120]
                if len(window) < 60:
                    continue
                scores.append(abs(analyze_closes(window, cfg)["score"]))
    if not scores:
        return {"error": "no windows"}
    over = sum(1 for v in scores if v > threshold)
    return {
        "windows": len(scores),
        "threshold": threshold,
        "median_abs_score": round(statistics.median(scores), 3),
        "pct_over_threshold": round(over / len(scores), 4),
        "interpretation": (
            f"the {threshold} bar is INSIDE the null - noise clears it "
            f"{over / len(scores):.1%} of the time"
            if over / len(scores) > 0.10 else
            f"noise clears {threshold} only {over / len(scores):.1%} of the "
            f"time - the threshold discriminates"),
    }


def rolling_folds(candles_by_symbol: dict, cfg: dict, folds: int) -> list:
    out = []
    for k in range(folds):
        fold_net, fold_trades, wins = 0.0, 0, 0
        for sym, candles in candles_by_symbol.items():
            size = len(candles) // folds
            part = candles[k * size:(k + 1) * size]
            if len(part) < 120:
                continue
            r = replay_symbol(part, cfg)
            for t in r["trades"]:
                fold_net += t["return_pct"]
                fold_trades += 1
                wins += 1 if t["return_pct"] > 0 else 0
        out.append({
            "fold": k + 1, "trades": fold_trades,
            "net_pct": round(fold_net, 3),
            "win_rate": round(wins / fold_trades, 4) if fold_trades else None,
        })
    return out


def run(sims: int = 100, folds: int = 6, days: int = 700) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    cfg = adopted_cfg(supabase)
    print(f"config under test: {json.dumps(cfg)}\n")

    candles = {}
    for sym in SYMBOLS:
        rows = load_candles_tf(supabase, sym, "1h", days)
        if len(rows) >= 200:
            candles[sym] = rows
            print(f"  {sym}: {len(rows)} 1h bars")
    if not candles:
        raise SystemExit("no 1h candles loaded")

    print("\n[1/3] permutation null (shuffled returns)...")
    perm = permutation_test(candles, cfg, sims)
    print("\n[2/3] score null (analyzer on noise)...")
    snull = score_null(candles, cfg, max(12, sims // 8), cfg["_threshold"])
    print("[3/3] rolling walk-forward folds...")
    fold_rows = rolling_folds(candles, cfg, folds)

    result = {"generated_at": datetime.datetime.now(
        datetime.timezone.utc).isoformat(),
        "config_under_test": cfg,
        "bars_per_symbol": {k: len(v) for k, v in candles.items()},
        "permutation_test": perm,
        "score_null": snull,
        "rolling_walk_forward": fold_rows}

    out_dir = pathlib.Path(__file__).resolve().parents[3] / "control" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    path = out_dir / f"validation-{stamp}.json"
    path.write_text(json.dumps(result, indent=1))

    print("\n" + "=" * 62)
    print(f"REAL   net {perm['real_net_pct']:+.2f}%  over {perm['real_trades']} "
          f"trades  WR {perm['real_win_rate']}")
    print(f"NULL   mean {perm['null_mean_net_pct']:+.2f}%  p95 "
          f"{perm['null_p95']:+.2f}%  max {perm['null_max']:+.2f}%")
    print(f"p-value {perm['p_value']}  ({perm['n_null_beating_real']} of "
          f"{sims} shuffles beat it)")
    print(f"-> {perm['interpretation']}")
    print(f"\nSCORE NULL: {snull.get('interpretation')}")
    print("\nfolds: " + "  ".join(
        f"#{f['fold']}:{f['net_pct']:+.1f}%/{f['trades']}t" for f in fold_rows))
    print(f"\n{path}")
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description="Is the edge real or an artifact?")
    ap.add_argument("--sims", type=int, default=100)
    ap.add_argument("--folds", type=int, default=6)
    ap.add_argument("--days", type=int, default=700)
    a = ap.parse_args()
    run(sims=a.sims, folds=a.folds, days=a.days)


if __name__ == "__main__":
    main()
