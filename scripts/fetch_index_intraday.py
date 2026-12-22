"""One-off intraday backfill for the band-fade backtest and the live VIX gate.

Two consumers need intraday index bars that the broker store does not hold
for the underlying indices:

  - the band-fade backtest, which reads ^GSPC / ^NDX 15m and 1h bars;
  - the live VIX gate (src/argus/vix.py), which compares the latest 15m
    ^VIX / ^VXN close with its trailing median.

Yahoo serves 15m bars only about 60 days back and 1h bars about 2 years, so
this is a single backfill of what is still available, not a history source;
vix.refresh keeps the 15m volatility tail current afterwards. Rows are
upserted into market_candles under their own index symbols (never mixed with
broker candles) and re-running is harmless. The data is for measuring
historical frequencies; it carries no claim of edge.

Run:  .venv/bin/python scripts/fetch_index_intraday.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config, vix  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

SYMBOLS = ("^GSPC", "^NDX", "^VIX", "^VXN")
# (Yahoo interval, Yahoo range): the furthest back Yahoo serves each interval
PULLS = (("15m", "60d"), ("1h", "730d"))
CHUNK = 500


def main() -> None:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    for symbol in SYMBOLS:
        for interval, range_ in PULLS:
            try:
                rows = vix.fetch_bars(symbol, interval, range_)
            except Exception as e:
                print(f"{symbol} {interval}: FAILED "
                      f"{type(e).__name__}: {str(e)[:120]}")
                continue
            for i in range(0, len(rows), CHUNK):
                supabase.insert("market_candles", rows[i:i + CHUNK],
                                on_conflict="symbol,timeframe,time",
                                merge=True)
            if rows:
                print(f"{symbol} {interval}: {len(rows)} bars  "
                      f"{rows[0]['time'][:16]} -> {rows[-1]['time'][:16]}")
            else:
                print(f"{symbol} {interval}: 0 bars")


if __name__ == "__main__":
    main()
