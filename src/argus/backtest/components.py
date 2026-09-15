"""Component diagnostic: does any single piece of evidence predict anything?

Fable's third recommendation (2026-09-15). The composite score is dead -
it loses to its own permutation null. But the composite is a weighted sum
of four components, and a sum can hide a signal whose sign is wrong.

So: bucket each component into quintiles over the whole history, and for
each bucket measure the MEAN FORWARD RETURN at the holding horizon. Twenty
numbers, no parameters, no fitting.

  - Monotone across quintiles, extremes differing by more than 2x
    round-trip cost -> a real conditional relationship, and a hypothesis
    worth a proper study.
  - Monotone with the OPPOSITE sign to how the component is used -> the
    system has been trading a real effect backwards. RSI and structure are
    the candidates: "RSI 22 sitting on support" is a mean-reversion LONG
    setup, and the live system shorts it.
  - Flat or non-monotone -> that component carries no information, and no
    weight vector recovers any.

This cannot be fooled by the exit machinery, the thresholds, or the sweep,
because it never simulates a trade. It is just: given this reading, what
happened next, on average, across thousands of bars.

Run:  python -m argus components [--horizon 12]
"""

import argparse
import datetime
import json
import pathlib
import statistics

from .. import config
from ..analysis import analyze_closes, DEFAULTS
from ..storage.supabase_client import SupabaseClient
from .sweep import load_candles_tf

SYMBOLS = ["US500m", "US30m", "USTECm"]
COMPONENTS = ["sig_trend", "sig_rsi", "sig_momentum", "sig_structure", "score"]
WARMUP = 120
QUINTILES = 5
# Round-trip cost on US500m: ~0.5pt spread each way on ~7,600 => ~0.013%.
# Doubled, per the gate's "2x quoted spread" rule.
ROUND_TRIP_COST_PCT = 0.026


def collect(candles: list, cfg: dict, horizon: int) -> list:
    """One row per bar: every component reading, and what price did over
    the next `horizon` bars. No trade simulation, no thresholds."""
    closes = [float(c["close"]) for c in candles]
    rows = []
    for i in range(WARMUP, len(closes) - horizon):
        window = closes[i - WARMUP:i + 1]
        r = analyze_closes(window, cfg)
        ind = r["indicators"]
        fwd = (closes[i + horizon] - closes[i]) / closes[i] * 100
        row = {"fwd_pct": fwd, "score": r["score"]}
        for k in COMPONENTS:
            if k != "score":
                row[k] = float(ind.get(k, 0.0))
        rows.append(row)
    return rows


def quintile_table(rows: list, key: str) -> list:
    vals = sorted(rows, key=lambda r: r[key])
    n = len(vals)
    size = n // QUINTILES
    out = []
    for q in range(QUINTILES):
        chunk = vals[q * size:(q + 1) * size] if q < QUINTILES - 1 else vals[q * size:]
        if not chunk:
            continue
        fwd = [c["fwd_pct"] for c in chunk]
        comp = [c[key] for c in chunk]
        out.append({
            "quintile": q + 1,
            "n": len(chunk),
            "component_range": [round(min(comp), 3), round(max(comp), 3)],
            "mean_fwd_pct": round(statistics.fmean(fwd), 4),
            "median_fwd_pct": round(statistics.median(fwd), 4),
            "pct_positive": round(sum(1 for v in fwd if v > 0) / len(fwd), 4),
            # standard error, so "is this distinguishable from zero" is answerable
            "stderr": round(statistics.pstdev(fwd) / (len(fwd) ** 0.5), 4),
        })
    return out


def verdict(table: list) -> str:
    means = [q["mean_fwd_pct"] for q in table]
    if len(means) < QUINTILES:
        return "insufficient data"
    spread = means[-1] - means[0]
    rising = all(means[i] <= means[i + 1] for i in range(len(means) - 1))
    falling = all(means[i] >= means[i + 1] for i in range(len(means) - 1))
    se = max(q["stderr"] for q in table)
    if abs(spread) < ROUND_TRIP_COST_PCT:
        return (f"FLAT — top-to-bottom spread {spread:+.4f}% is inside the "
                f"{ROUND_TRIP_COST_PCT}% round-trip cost. No information.")
    if abs(spread) < 2 * se:
        return (f"NOISE — spread {spread:+.4f}% is within 2 standard errors "
                f"({2 * se:.4f}%). Not distinguishable from zero.")
    if rising:
        return (f"MONOTONE RISING, spread {spread:+.4f}% — high readings "
                f"precede higher returns. Used with a POSITIVE sign, correct.")
    if falling:
        return (f"MONOTONE FALLING, spread {spread:+.4f}% — high readings "
                f"precede LOWER returns. The system uses this with a "
                f"POSITIVE sign: it is trading this component BACKWARDS.")
    return (f"NON-MONOTONE, spread {spread:+.4f}% — no consistent "
            f"relationship across the range.")


def run(horizon: int = 12, days: int = 900) -> dict:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    brain = supabase.select_one("brain_settings", {"id": 1}) or {}
    cfg = dict(DEFAULTS)
    for k in cfg:
        if brain.get(k) is not None:
            cfg[k] = brain[k]

    all_rows = []
    per_symbol = {}
    for sym in SYMBOLS:
        candles = load_candles_tf(supabase, sym, "1h", days)
        if len(candles) < WARMUP + horizon + 200:
            continue
        rows = collect(candles, cfg, horizon)
        per_symbol[sym] = len(rows)
        all_rows += rows
        print(f"  {sym}: {len(rows)} bar-observations")

    if not all_rows:
        raise SystemExit("not enough candle history")

    print(f"\nforward horizon: {horizon} bars (1h) = {horizon * 60} minutes")
    print(f"round-trip cost assumed: {ROUND_TRIP_COST_PCT}%\n")

    out = {}
    for key in COMPONENTS:
        table = quintile_table(all_rows, key)
        v = verdict(table)
        out[key] = {"quintiles": table, "verdict": v}
        print("=" * 76)
        print(f"{key}")
        print(f"{'quintile':>9}{'n':>8}{'range':>20}{'mean fwd%':>12}"
              f"{'% up':>8}{'±SE':>9}")
        for q in table:
            print(f"{q['quintile']:>9}{q['n']:>8}"
                  f"{str(q['component_range']):>20}"
                  f"{q['mean_fwd_pct']:>12.4f}{q['pct_positive']:>8.3f}"
                  f"{q['stderr']:>9.4f}")
        print(f"  -> {v}")

    payload = {"generated_at": datetime.datetime.now(
        datetime.timezone.utc).isoformat(),
        "horizon_bars": horizon, "horizon_minutes": horizon * 60,
        "round_trip_cost_pct": ROUND_TRIP_COST_PCT,
        "observations": len(all_rows), "per_symbol": per_symbol,
        "components": out}
    d = pathlib.Path(__file__).resolve().parents[3] / "control" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    path = d / f"components-{stamp}.json"
    path.write_text(json.dumps(payload, indent=1))
    print("=" * 76)
    print(f"\n{path}")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Quintile forward-return table per evidence component")
    ap.add_argument("--horizon", type=int, default=12, help="bars (1h each)")
    ap.add_argument("--days", type=int, default=900)
    a = ap.parse_args()
    run(horizon=a.horizon, days=a.days)


if __name__ == "__main__":
    main()
