"""Measure the index band-fade rule on the candles argus has stored.

For each stored series (the broker CFDs' 1m candles resampled to 15m, and
the ^GSPC / ^NDX index candles at 15m and 1h) this runs bands.backtest for
levels 1..5 with both exit styles, next to bands.random_baseline: random
entries with the same exits and the same number of trades. The baseline is
the point - a rule is only interesting where it beats it, and across many
series, levels and exit styles some rows will beat it by chance alone.

The VIX gate (level 1 only) uses the volatility index's own 15m closes from
market_candles (^VIX for the S&P series, ^VXN for the Nasdaq series): calm
means the latest completed close is at or below the median of the trailing
vix.SESSION_BARS * vix.TRAILING_SESSIONS closes (the rule vix.regime applies
live), using only bars that had completed before the setup bar started.

Read-only: it selects from market_candles and writes nothing anywhere.

Run:  .venv/bin/python scripts/backtest_bands.py
"""

import bisect
import datetime
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import bands, config, vix  # noqa: E402
from argus.analysis import resample_ohlc  # noqa: E402
from argus.storage.supabase_client import SupabaseClient, SupabaseError  # noqa: E402

# (symbol, stored timeframe, bar minutes, spread in index points, vol index)
SERIES = [
    ("US500m", "1m", 15, 0.5, "^VIX"),
    ("USTECm", "1m", 15, 2.0, "^VXN"),
    ("^GSPC", "15m", 15, 0.5, "^VIX"),
    ("^NDX", "15m", 15, 2.0, "^VXN"),
    ("^GSPC", "1h", 60, 0.5, "^VIX"),
    ("^NDX", "1h", 60, 2.0, "^VXN"),
]
CHUNK = 20000                                  # rows per keyset step
VIX_WINDOW = vix.SESSION_BARS * vix.TRAILING_SESSIONS
VIX_BAR = datetime.timedelta(minutes=15)       # vix.TIMEFRAME


def parse_ts(value) -> datetime.datetime:
    if isinstance(value, datetime.datetime):
        t = value
    else:
        t = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return t.replace(tzinfo=datetime.timezone.utc) if t.tzinfo is None else t


def read_candles(supabase, symbol: str, timeframe: str) -> list:
    """Every stored candle for one series, oldest first. Steps through the
    table by time (time > the last row seen) so no single offset gets deep;
    each step is a select_all, which pages past PostgREST's 1000-row cap."""
    rows: list = []
    last = None
    while True:
        filters = {"symbol": symbol, "timeframe": timeframe}
        if last is not None:
            filters["time"] = f"gt.{last}"
        chunk = supabase.select_all(
            "market_candles", filters, "time,open,high,low,close",
            order="time.asc", limit=CHUNK) or []
        rows.extend(r for r in chunk if None not in (
            r.get("open"), r.get("high"), r.get("low"), r.get("close")))
        if len(chunk) < CHUNK:
            return rows
        last = chunk[-1]["time"]


def stored_bars(rows: list) -> list:
    """Stored bars as they are: a vendor's bar start (Yahoo's hourly bars
    start at :30) must not be re-bucketed onto the wall clock."""
    return [{"time": parse_ts(r["time"]), "open": float(r["open"]),
             "high": float(r["high"]), "low": float(r["low"]),
             "close": float(r["close"])} for r in rows]


def make_calm_at(vix_rows: list):
    """datetime -> True / False / None for the volatility index at that time.

    Trailing median of the VIX_WINDOW completed 15m closes at or before
    `ts` (a bar counts once its whole 15 minutes are in the past, so nothing
    after `ts` leaks in); calm = the latest of them is at or below that
    median. None when fewer than vix.MIN_ROWS closes exist."""
    times = [parse_ts(r["time"]) for r in vix_rows]
    closes = [float(r["close"]) for r in vix_rows]

    def calm_at(ts):
        cut = bisect.bisect_right(times, parse_ts(ts) - VIX_BAR)
        window = closes[max(0, cut - VIX_WINDOW):cut]
        if len(window) < vix.MIN_ROWS:
            return None
        return window[-1] <= statistics.median(window)

    return calm_at


def span(rows: list) -> str:
    return f"{str(rows[0]['time'])[:10]} -> {str(rows[-1]['time'])[:10]}"


def row_text(symbol, tf, level, exits, res, base) -> str:
    return (f"{symbol:<7} {tf:<3} L{level} {exits:<5} "
            f"{res['n']:>5} {res['win_rate'] * 100:5.1f} "
            f"{res['avg_pts']:+8.2f} {res['total_net']:+10.1f} "
            f"{res['profit_factor']:6.2f} | "
            f"{base['n']:>5} {base['win_rate'] * 100:5.1f} "
            f"{base['total_net']:+10.1f} {base['profit_factor']:6.2f}")


def main() -> None:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    vix_calm = {}   # volatility index symbol -> calm_at callable, or None

    print(f"{'symbol':<7} {'tf':<3} {'lv'} {'exits':<5} "
          f"{'n':>5} {'win%':>5} {'avg':>8} {'net':>10} {'pf':>6} | "
          f"{'n':>5} {'win%':>5} {'net':>10} {'pf':>6}   (right of | = random baseline)")
    for symbol, stored_tf, minutes, spread, vol_index in SERIES:
        try:
            rows = read_candles(supabase, symbol, stored_tf)
            if vol_index not in vix_calm:
                vix_rows = read_candles(supabase, vol_index, vix.TIMEFRAME)
                vix_calm[vol_index] = make_calm_at(vix_rows) if vix_rows else None
                print(f"# {vol_index} {vix.TIMEFRAME}: "
                      + (span(vix_rows) + f" ({len(vix_rows)} bars)" if vix_rows
                         else "no rows - level 1 runs ungated"))
        except SupabaseError as e:
            print(f"# {symbol} {stored_tf}: read failed: {e}")
            continue
        if not rows:
            print(f"# {symbol} {stored_tf}: no rows")
            continue
        bars = resample_ohlc(rows, minutes) if stored_tf == "1m" else stored_bars(rows)
        print(f"# {symbol} {stored_tf} -> {minutes}m bars: {span(rows)} "
              f"({len(rows)} rows, {len(bars)} bars)")
        for level in sorted(bands.LEVELS):
            for exits in bands.EXITS:
                res = bands.backtest(bars, level, spread, exits,
                                     vix_calm_at=vix_calm[vol_index])
                base = bands.random_baseline(bars, res["n"], level, spread, exits)
                print(row_text(symbol, f"{minutes}m" if minutes < 60 else "1h",
                               level, exits, res, base))
    print("These are historical frequencies after a fixed spread, with trailing "
          "medians and one trade at a time.")
    print("Nothing here is a forecast, and a row that beats its baseline once "
          "among this many is not evidence of an edge.")


if __name__ == "__main__":
    main()
