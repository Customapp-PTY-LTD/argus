"""Hypothesis bench: does ANY signal family show structure on this data?

The 6,831-config sweep searched thresholds, weights, horizons and exits -
all parameters of ONE hypothesis (a momentum composite). The permutation
test (2026-09-15) showed that hypothesis has no predictive content: on
shuffled returns, where no trend or momentum exists, it earns MORE than on
the real market (real +13.2%, null mean +24.9%, p=0.68).

So the question is no longer "which parameters", it is "is there any
exploitable structure in these instruments at all". This bench answers
that the only honest way:

  - Several GENUINELY DIFFERENT signal families, not variations of one.
  - Each scored against its own permutation null, so "does it beat
    shuffled returns" is the test, not "is the number positive".
  - A multiple-comparisons correction stated UP FRONT. Testing k families
    means the best of them clears p<0.05 by chance roughly k*5% of the
    time; the sweep's failure to account for 6,831 draws is exactly how it
    produced a phantom "+18.2% out-of-sample edge". Bonferroni threshold
    is printed with the results and applied in the verdict.

A family that survives is a candidate to build on. A family that does not
is closed - and closing hypotheses cheaply is the point.

Run:  python -m argus hypotheses [--sims N]
"""

import argparse
import datetime
import json
import pathlib
import random
import statistics

from .. import config
from ..analysis import analyze_closes, DEFAULTS
from ..storage.supabase_client import SupabaseClient
from .sweep import load_candles_tf
from .validate import _shuffled

SYMBOLS = ["US500m", "US30m", "USTECm"]
WARMUP = 60          # bars of history each signal may look back over
HORIZON = 12         # 1h bars = 720 minutes, the adopted holding period


# ── signal families ──────────────────────────────────────────────────────
# Each takes the closes/highs/lows up to and including bar i and returns a
# score in [-1, +1]; 0 means no opinion. None of them may look forward.

def _rsi(closes, period=14):
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for a, b in zip(closes[-period - 1:-1], closes[-period:]):
        d = b - a
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag, al = statistics.fmean(gains), statistics.fmean(losses)
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def h_momentum_composite(c, h, l, cfg):
    """CONTROL - the live system, so the bench can be sanity-checked."""
    return analyze_closes(c[-120:], cfg)["score"]


def h_mean_reversion(c, h, l, cfg):
    """Buy oversold, sell overbought - the OPPOSITE sign to the live
    system, which shorts into RSI 19-29 prints at the low of the range."""
    r = _rsi(c)
    if r <= 30:
        return min(1.0, (30 - r) / 20)
    if r >= 70:
        return -min(1.0, (r - 70) / 20)
    return 0.0


def h_breakout(c, h, l, cfg):
    """Continuation on a genuine range break - the distinction the deep
    review drew: a break of the range, not a touch of its edge."""
    look = 24
    if len(h) < look + 1:
        return 0.0
    hi, lo = max(h[-look - 1:-1]), min(l[-look - 1:-1])
    if c[-1] > hi:
        return 1.0
    if c[-1] < lo:
        return -1.0
    return 0.0


def h_time_of_day(c, h, l, cfg, hours=None):
    """Session effect: US cash open vs the rest. Pure calendar, no price."""
    hour = hours[-1] if hours else None
    if hour is None:
        return 0.0
    if 13 <= hour <= 15:      # 09:30-16:00 ET in UTC, roughly
        return 1.0
    if 21 <= hour or hour <= 1:
        return -1.0
    return 0.0


def h_vol_regime_momentum(c, h, l, cfg):
    """Momentum, but only when realised vol is in its lower half - the
    classic 'trends persist in calm, chop in panic' conditioning."""
    if len(c) < 40:
        return 0.0
    rets = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
    recent = statistics.pstdev(rets[-20:])
    baseline = statistics.pstdev(rets[-60:]) if len(rets) >= 60 else recent
    if baseline == 0 or recent > baseline:
        return 0.0
    return analyze_closes(c[-120:], cfg)["score"]


def h_overnight_gap(c, h, l, cfg):
    """Fade the gap: the single most documented index anomaly."""
    if len(c) < 3:
        return 0.0
    gap = (c[-1] - c[-2]) / c[-2]
    if abs(gap) < 0.002:
        return 0.0
    return -1.0 if gap > 0 else 1.0


FAMILIES = {
    "momentum_composite (live, control)": h_momentum_composite,
    "mean_reversion_rsi": h_mean_reversion,
    "breakout_continuation": h_breakout,
    "time_of_day_session": h_time_of_day,
    "vol_regime_momentum": h_vol_regime_momentum,
    "overnight_gap_fade": h_overnight_gap,
}


# ── simulator ────────────────────────────────────────────────────────────

def simulate(candles, fn, cfg, threshold=0.5, horizon=HORIZON,
             sl_pct=0.68, tp_pct=1.02):
    """Non-overlapping trades: one position at a time, held `horizon` bars
    unless the stop or target is touched first. Returns per-trade percent
    returns, direction-adjusted, costs excluded (they only make it worse)."""
    closes = [float(x["close"]) for x in candles]
    highs = [float(x["high"]) for x in candles]
    lows = [float(x["low"]) for x in candles]
    hours = []
    for x in candles:
        t = x.get("time")
        try:
            hours.append(datetime.datetime.fromisoformat(
                str(t).replace("Z", "+00:00")).hour)
        except (ValueError, TypeError):
            hours.append(None)

    out, i = [], WARMUP
    while i < len(closes) - horizon - 1:
        try:
            if fn is h_time_of_day:
                score = fn(closes[:i + 1], highs[:i + 1], lows[:i + 1], cfg,
                           hours[:i + 1])
            else:
                score = fn(closes[:i + 1], highs[:i + 1], lows[:i + 1], cfg)
        except Exception:
            score = 0.0
        if score is None or abs(score) < threshold:
            i += 1
            continue
        d = 1 if score > 0 else -1
        entry = closes[i]
        stop = entry * (1 - d * sl_pct / 100)
        target = entry * (1 + d * tp_pct / 100)
        ret = None
        for j in range(i + 1, min(i + 1 + horizon, len(closes))):
            if d == 1 and lows[j] <= stop or d == -1 and highs[j] >= stop:
                ret = -sl_pct
                break
            if d == 1 and highs[j] >= target or d == -1 and lows[j] <= target:
                ret = tp_pct
                break
        if ret is None:
            exit_px = closes[min(i + horizon, len(closes) - 1)]
            ret = d * (exit_px - entry) / entry * 100
        out.append(ret)
        i += horizon          # non-overlapping
    return out


def _score(rets):
    if not rets:
        return {"trades": 0, "net_pct": 0.0, "win_rate": None, "mean_pct": 0.0}
    wins = sum(1 for r in rets if r > 0)
    return {"trades": len(rets), "net_pct": round(sum(rets), 3),
            "win_rate": round(wins / len(rets), 4),
            "mean_pct": round(statistics.fmean(rets), 5)}


def test_family(name, fn, candles_by_symbol, cfg, sims, rng) -> dict:
    real = []
    for sym, candles in candles_by_symbol.items():
        real += simulate(candles, fn, cfg)
    real_stats = _score(real)

    nulls = []
    for _ in range(sims):
        rets = []
        for sym, candles in candles_by_symbol.items():
            rets += simulate(_shuffled(candles, rng), fn, cfg)
        nulls.append(sum(rets))
    beat = sum(1 for v in nulls if v >= real_stats["net_pct"])
    p = (beat + 1) / (sims + 1)
    return {
        "family": name, **real_stats,
        "null_mean_net_pct": round(statistics.fmean(nulls), 3) if nulls else None,
        "null_p95": round(sorted(nulls)[int(sims * 0.95)], 3) if sims else None,
        "p_value": round(p, 4),
        "beats_noise": p < 0.05,
    }


def run(sims: int = 60, days: int = 700) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    brain = supabase.select_one("brain_settings", {"id": 1}) or {}
    cfg = dict(DEFAULTS)
    for k in cfg:
        if brain.get(k) is not None:
            cfg[k] = brain[k]

    candles = {}
    for sym in SYMBOLS:
        rows = load_candles_tf(supabase, sym, "1h", days)
        if len(rows) >= 300:
            candles[sym] = rows
            print(f"  {sym}: {len(rows)} 1h bars")

    k = len(FAMILIES)
    bonferroni = 0.05 / k
    print(f"\n{k} families x {sims} permutations each")
    print(f"Bonferroni-corrected significance: p < {bonferroni:.4f}\n")

    rng = random.Random(97)
    results = []
    for name, fn in FAMILIES.items():
        print(f"  testing {name} ...", flush=True)
        results.append(test_family(name, fn, candles, cfg, sims, rng))

    results.sort(key=lambda r: r["p_value"])
    survivors = [r for r in results if r["p_value"] < bonferroni]

    print("\n" + "=" * 78)
    print(f"{'family':<38}{'trades':>7}{'WR':>8}{'net%':>9}{'null%':>9}{'p':>8}")
    for r in results:
        print(f"{r['family']:<38}{r['trades']:>7}"
              f"{(r['win_rate'] or 0):>8.3f}{r['net_pct']:>9.1f}"
              f"{(r['null_mean_net_pct'] or 0):>9.1f}{r['p_value']:>8.3f}")
    print("=" * 78)
    print(f"\nsurvivors at p < {bonferroni:.4f}: "
          f"{[r['family'] for r in survivors] or 'NONE'}")

    payload = {"generated_at": datetime.datetime.now(
        datetime.timezone.utc).isoformat(),
        "families_tested": k, "permutations_each": sims,
        "bonferroni_threshold": round(bonferroni, 5),
        "results": results,
        "survivors": [r["family"] for r in survivors]}
    d = pathlib.Path(__file__).resolve().parents[3] / "control" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    path = d / f"hypotheses-{stamp}.json"
    path.write_text(json.dumps(payload, indent=1))
    print(f"\n{path}")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(description="Do any signal families beat noise?")
    ap.add_argument("--sims", type=int, default=60)
    ap.add_argument("--days", type=int, default=700)
    a = ap.parse_args()
    run(sims=a.sims, days=a.days)


if __name__ == "__main__":
    main()
