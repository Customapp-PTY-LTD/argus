"""The gate: no signal trades until it passes all of this.

Written from section 7 of control/reports/deep-review-20260915114602.md,
as executable conditions rather than prose, so a candidate cannot skip one
the way the 6,831-config sweep skipped every one of them.

Offline conditions (this module):

  1. QUINTILE MONOTONICITY - signal quintiles vs mean forward return,
     monotone, extremes differing by more than 2x round-trip cost.
  2. DEMEANED BLOCK-BOOTSTRAP NULL - 24-bar blocks, 500 sims, real above
     the null's 95th percentile. Blocks preserve volatility clustering;
     DEMEANING removes the drift that made the earlier IID null sit at
     +25% and flattered nothing. This is a harder null than the shuffle
     that killed the old signal, on purpose.
  3. ROLLING WALK-FORWARD - >= 8 folds, >= 6 positive, mean > 2 SE.
  4. COSTS - 2x quoted spread, plus swap for the holding period, plus 1pt
     slippage, charged on every trade.
  5. BOTH SIDES - long and short each profitable over the sample, or the
     signal is declared long-only up front and tested only that way.
  6. CONFIG BUDGET - at most 20 configurations examined in TOTAL across
     the whole research effort, every one logged including failures. The
     count lives in control/reports/gate-ledger.json and only goes up.

Live conditions (not this module, and they come after):
  7. 60 trading days shadow, orders disabled, >= 100 signals, realised
     forward return per signal within 1 SE of backtest.
  8. Then minimum lot, one position, R120 daily cap, 10% drawdown kill
     from a correctly maintained peak.

Run:  python -m argus gate [--candidate NAME] [--sims 500]
"""

import argparse
import datetime
import json
import pathlib
import random
import statistics

from .. import config
from ..storage.supabase_client import SupabaseClient
from .sweep import load_candles_tf

SYMBOLS = ["US500m", "US30m", "USTECm"]
# The broker is the wrong archive for a long study: Exness serves daily
# bars back to 2022-08-01 only and dense hourly only from 2021, which is
# why the 2026-09-16 run saw 2.6 years of a rising market and said the
# dataset could not evaluate a timing rule. The underlying indices carry
# decades (^GSPC to 1970), already stored at 1d by
# scripts/fetch_index_history.py. Same instruments, real history.
INDEX_SYMBOLS = ["^GSPC", "^NDX", "^DJI"]
LEDGER = "gate-ledger.json"
CONFIG_BUDGET = 20

# Cost model, condition 4. US500m spread ~0.5pt on ~7,600 = 0.0066% one way.
SPREAD_PCT = 0.0066
SLIPPAGE_PCT = 0.0131          # 1 pt
SWAP_PCT_PER_DAY = 0.01        # CFD financing, order-of-magnitude


def round_trip_cost(hold_days: float) -> float:
    """2x quoted spread + slippage + swap for the holding period."""
    return (2 * SPREAD_PCT * 2) + SLIPPAGE_PCT + SWAP_PCT_PER_DAY * hold_days


# ── data ─────────────────────────────────────────────────────────────────

def to_daily(candles: list) -> list:
    """1h bars -> daily. The literature-backed effects live at daily-to-
    monthly scale; the old system tested everything at 12 hours."""
    days = {}
    for c in candles:
        try:
            t = datetime.datetime.fromisoformat(
                str(c["time"]).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        k = t.date().isoformat()
        d = days.get(k)
        if d is None:
            days[k] = {"date": k, "open": float(c["open"]),
                       "high": float(c["high"]), "low": float(c["low"]),
                       "close": float(c["close"])}
        else:
            d["high"] = max(d["high"], float(c["high"]))
            d["low"] = min(d["low"], float(c["low"]))
            d["close"] = float(c["close"])
    return [days[k] for k in sorted(days)]


# ── pre-registered candidates ────────────────────────────────────────────
# Registered BEFORE testing, each with a stated reason and horizon, per the
# gate's "hypothesis first, sweep never". Each returns +1 long, -1 short,
# 0 flat, given closes up to and including bar i.

def c_tsmom_3m(closes, i, meta):
    """Time-series momentum, 3-month lookback, 1-month hold.
    Moskowitz/Ooi/Pedersen 2012: past 3-12 month returns predict the next
    month across futures and indices. LONG-ONLY declared: the short side of
    index TSMOM is where most of its historical pain sits."""
    look = 63
    if i < look:
        return 0
    return 1 if closes[i] > closes[i - look] else 0


def c_tsmom_12m(closes, i, meta):
    """Same effect, 12-month lookback - the canonical horizon. LONG-ONLY."""
    look = 252
    if i < look:
        return 0
    return 1 if closes[i] > closes[i - look] else 0


def c_vol_regime_long(closes, i, meta):
    """Be long only when 20-day realised volatility is below its 1-year
    median. Volatility-managed portfolios (Moreira/Muir 2017): scaling
    exposure down in high vol raises risk-adjusted return. LONG-ONLY."""
    if i < 252:
        return 0
    rets = [closes[j] / closes[j - 1] - 1 for j in range(i - 251, i + 1)]
    recent = statistics.pstdev(rets[-20:])
    med = statistics.median(
        [statistics.pstdev(rets[k:k + 20]) for k in range(0, 232, 20)])
    return 1 if recent < med else 0


def c_trend_200d(closes, i, meta):
    """Long above the 200-day moving average, flat below. The oldest and
    most-replicated index timing rule (Faber 2007). LONG-ONLY."""
    look = 200
    if i < look:
        return 0
    return 1 if closes[i] > statistics.fmean(closes[i - look:i]) else 0


CANDIDATES = {
    "tsmom_3m_hold_21d": (c_tsmom_3m, 21, True),
    "tsmom_12m_hold_21d": (c_tsmom_12m, 21, True),
    "vol_regime_long_hold_21d": (c_vol_regime_long, 21, True),
    "trend_200d_hold_21d": (c_trend_200d, 21, True),
}


# ── simulator ────────────────────────────────────────────────────────────

def simulate(daily, fn, hold_days, long_only):
    """Non-overlapping holds, costs charged per trade."""
    closes = [d["close"] for d in daily]
    cost = round_trip_cost(hold_days)
    out, i = [], 0
    while i < len(closes) - hold_days - 1:
        sig = fn(closes, i, daily)
        if sig == 0 or (long_only and sig < 0):
            i += 1
            continue
        entry, exit_px = closes[i], closes[i + hold_days]
        gross = sig * (exit_px - entry) / entry * 100
        out.append({"ret": gross - cost, "side": sig, "entry_i": i})
        i += hold_days
    return out


def block_bootstrap(daily, rng, block=24):
    """Demeaned block bootstrap: resample 24-bar blocks of returns, then
    subtract the mean so the null has ZERO drift. Volatility clustering
    survives; the free beta does not."""
    closes = [d["close"] for d in daily]
    rets = [closes[j] / closes[j - 1] - 1 for j in range(1, len(closes))]
    mu = statistics.fmean(rets)
    rets = [r - mu for r in rets]
    n_blocks = len(rets) // block + 1
    drawn = []
    for _ in range(n_blocks):
        s = rng.randrange(0, max(1, len(rets) - block))
        drawn += rets[s:s + block]
    drawn = drawn[:len(rets)]
    price, out = closes[0], []
    for j, r in enumerate(drawn):
        price = price * (1 + r)
        out.append({"date": daily[j]["date"], "open": price, "high": price,
                    "low": price, "close": price})
    return out


# ── the conditions ───────────────────────────────────────────────────────

def cond_quintiles(daily_by_symbol, fn, hold_days, long_only):
    """Condition 1 - a binary signal has two buckets, not five, so this
    reports the conditional means for signal-on vs signal-off."""
    on, off = [], []
    for sym, daily in daily_by_symbol.items():
        closes = [d["close"] for d in daily]
        for i in range(252, len(closes) - hold_days):
            fwd = (closes[i + hold_days] - closes[i]) / closes[i] * 100
            (on if fn(closes, i, daily) != 0 else off).append(fwd)
    if not on or not off:
        return {"pass": False, "reason": "one bucket empty"}
    spread = statistics.fmean(on) - statistics.fmean(off)
    se = (statistics.pstdev(on) / len(on) ** 0.5
          + statistics.pstdev(off) / len(off) ** 0.5)
    threshold = 2 * round_trip_cost(hold_days)
    return {
        "pass": spread > threshold and spread > 2 * se,
        "signal_on_mean_pct": round(statistics.fmean(on), 4), "n_on": len(on),
        "signal_off_mean_pct": round(statistics.fmean(off), 4), "n_off": len(off),
        "spread_pct": round(spread, 4),
        "needs_above_pct": round(max(threshold, 2 * se), 4),
    }


def _random_timing(daily, hold_days, n_trades, long_only, rng):
    """Same number of long trades, same holding period, entries chosen at
    random on the REAL series. Drift is preserved, so this isolates the
    only thing a timing rule can add: the timing."""
    closes = [d["close"] for d in daily]
    cost = round_trip_cost(hold_days)
    total = 0.0
    hi = len(closes) - hold_days - 1
    for _ in range(n_trades):
        i = rng.randrange(0, max(1, hi))
        total += ((closes[i + hold_days] - closes[i]) / closes[i] * 100) - cost
    return total


def cond_bootstrap(daily_by_symbol, fn, hold_days, long_only, sims, rng):
    """Two nulls, because a long-only timing rule needs both.

    RANDOM-TIMING (the one that decides it): identical trade count and
    holding period, entries placed at random on the real series. A
    demeaned bootstrap alone is not a valid test here - it strips the
    drift out of the null while the strategy still collects it, so ANY
    long-biased rule clears it trivially. The first version of this
    function did that and reported four spurious passes.

    BUY-AND-HOLD: the benchmark a timing rule actually has to beat. Being
    long is free; only timing has to earn its keep."""
    real, per_symbol_n = 0.0, {}
    for sym, d in daily_by_symbol.items():
        trades = simulate(d, fn, hold_days, long_only)
        per_symbol_n[sym] = len(trades)
        real += sum(t["ret"] for t in trades)

    nulls = []
    for k in range(sims):
        tot = 0.0
        for sym, d in daily_by_symbol.items():
            tot += _random_timing(d, hold_days, per_symbol_n[sym],
                                  long_only, rng)
        nulls.append(tot)
        if (k + 1) % 100 == 0:
            print(f"      random-timing null {k + 1}/{sims}", flush=True)
    nulls.sort()
    p95 = nulls[int(sims * 0.95)]
    beat = sum(1 for v in nulls if v >= real)

    bh = 0.0
    for sym, d in daily_by_symbol.items():
        c = [x["close"] for x in d]
        bh += (c[-1] - c[0]) / c[0] * 100
    return {"pass": real > p95, "real_net_pct": round(real, 3),
            "trades": sum(per_symbol_n.values()),
            "random_timing_mean": round(statistics.fmean(nulls), 3),
            "random_timing_p95": round(p95, 3),
            "p_value": round((beat + 1) / (sims + 1), 4),
            "buy_and_hold_pct": round(bh, 3),
            "beats_buy_and_hold": real > bh}


def cond_folds(daily_by_symbol, fn, hold_days, long_only, folds=8):
    """Signals are computed on the FULL series and only the trades whose
    entry falls inside a fold are attributed to it. Slicing the data first
    starved every long-lookback rule of its history and returned eight
    empty folds - the first version of this function did exactly that."""
    nets = []
    for k in range(folds):
        tot = 0.0
        for sym, d in daily_by_symbol.items():
            size = len(d) // folds
            lo, hi = k * size, (k + 1) * size
            tot += sum(t["ret"] for t in
                       simulate(d, fn, hold_days, long_only)
                       if lo <= t["entry_i"] < hi)
        nets.append(round(tot, 3))
    pos = sum(1 for v in nets if v > 0)
    mean = statistics.fmean(nets) if nets else 0
    se = (statistics.pstdev(nets) / len(nets) ** 0.5) if len(nets) > 1 else 0
    return {"pass": pos >= 6 and mean > 2 * se, "folds": nets,
            "positive": pos, "mean": round(mean, 3),
            "two_se": round(2 * se, 3)}


def cond_both_sides(daily_by_symbol, fn, hold_days, long_only):
    if long_only:
        return {"pass": True, "note": "declared LONG-ONLY up front, "
                                      "tested long-only"}
    longs = shorts = 0.0
    for sym, d in daily_by_symbol.items():
        for t in simulate(d, fn, hold_days, False):
            if t["side"] > 0:
                longs += t["ret"]
            else:
                shorts += t["ret"]
    return {"pass": longs > 0 and shorts > 0,
            "long_net_pct": round(longs, 3), "short_net_pct": round(shorts, 3)}


def ledger_path():
    d = pathlib.Path(__file__).resolve().parents[3] / "control" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d / LEDGER


def bump_ledger(names: list) -> dict:
    p = ledger_path()
    book = json.loads(p.read_text()) if p.exists() else {"examined": []}
    for n in names:
        book["examined"].append(
            {"config": n, "at": datetime.datetime.now(
                datetime.timezone.utc).isoformat()})
    book["total_examined"] = len(book["examined"])
    book["budget"] = CONFIG_BUDGET
    book["remaining"] = CONFIG_BUDGET - book["total_examined"]
    p.write_text(json.dumps(book, indent=1))
    return book


def run(candidate: str | None = None, sims: int = 500, days: int = 1600,
        index: bool = False) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    daily = {}
    # Index series are already daily, so they load straight; broker series
    # are hourly and get folded down.
    symbols = INDEX_SYMBOLS if index else SYMBOLS
    source_tf = "1d" if index else "1h"
    for sym in symbols:
        rows = load_candles_tf(supabase, sym, source_tf, days)
        d = to_daily(rows)
        if len(d) >= 400:
            daily[sym] = d
            print(f"  {sym}: {len(d)} daily bars "
                  f"({d[0]['date']} → {d[-1]['date']})")
    if not daily:
        raise SystemExit("not enough history")

    todo = ({candidate: CANDIDATES[candidate]} if candidate
            else dict(CANDIDATES))
    book = bump_ledger(list(todo))
    print(f"\nconfig budget: {book['total_examined']}/{CONFIG_BUDGET} "
          f"examined, {book['remaining']} remaining")
    if book["remaining"] < 0:
        print("  !! BUDGET EXCEEDED - every further config inflates the "
              "multiple-comparisons problem")

    rng = random.Random(4242)
    results = {}
    for name, (fn, hold, long_only) in todo.items():
        print(f"\n--- {name} (hold {hold}d"
              f"{', LONG-ONLY' if long_only else ''}) ---")
        conds = {}
        conds["1_quintiles"] = cond_quintiles(daily, fn, hold, long_only)
        print(f"    1 conditional means: {conds['1_quintiles']}")
        conds["4_costs"] = {"pass": True,
                            "round_trip_pct": round(round_trip_cost(hold), 4),
                            "note": "charged on every simulated trade"}
        conds["5_both_sides"] = cond_both_sides(daily, fn, hold, long_only)
        print(f"    5 both sides: {conds['5_both_sides']}")
        conds["3_folds"] = cond_folds(daily, fn, hold, long_only)
        print(f"    3 rolling folds: {conds['3_folds']}")
        print("    2 demeaned block bootstrap ...")
        conds["2_bootstrap"] = cond_bootstrap(daily, fn, hold, long_only,
                                              sims, rng)
        print(f"    2 bootstrap: {conds['2_bootstrap']}")
        passed = all(c.get("pass") for c in conds.values())
        results[name] = {"conditions": conds, "PASSES_GATE": passed}
        print(f"    => {'PASSES' if passed else 'FAILS'}")

    payload = {"generated_at": datetime.datetime.now(
        datetime.timezone.utc).isoformat(),
        "sims": sims, "ledger": book, "results": results}
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    path = ledger_path().parent / f"gate-{stamp}.json"
    path.write_text(json.dumps(payload, indent=1))

    print("\n" + "=" * 70)
    for n, r in results.items():
        print(f"{'PASS' if r['PASSES_GATE'] else 'FAIL'}  {n}")
    print(f"\n{path}")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(description="Run a candidate through the gate")
    ap.add_argument("--candidate", default=None, choices=list(CANDIDATES))
    ap.add_argument("--sims", type=int, default=500)
    ap.add_argument("--days", type=int, default=1600)
    ap.add_argument("--index", action="store_true",
                    help="run on the underlying indices (^GSPC/^NDX/^DJI, "
                         "decades of daily history) instead of the broker's "
                         "short CFD archive")
    a = ap.parse_args()
    run(candidate=a.candidate, sims=a.sims, days=a.days, index=a.index)


if __name__ == "__main__":
    main()
