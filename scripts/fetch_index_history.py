"""Decades of daily index history, from the index itself.

The broker is the wrong place to ask for long history: Exness keeps ~4
years of daily bars on its synthetic CFDs (US500m stops at 2022-08-01) and
dense hourly only from 2021. That is why the 2026-09-16 gate run could
only see 2.6 years of a rising market and concluded the dataset could not
evaluate a timing rule.

The underlying indices have public daily history back to 1970. For a
daily-bar TIMING study that is the better series anyway - no CFD spread,
no synthetic roll, no broker-specific quirks - as long as the round-trip
cost is modelled separately, which the gate already does.

Stored under their own symbols (^GSPC, ^NDX, ^DJI) so broker candles are
never mixed with index candles.

Run:  .venv/bin/python scripts/fetch_index_history.py
"""

import datetime
import json
import urllib.parse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

# index symbol -> the broker CFD that tracks it, for the record
INDICES = {"^GSPC": "US500m", "^NDX": "USTECm", "^DJI": "US30m"}
CHUNK = 500
UA = {"User-Agent": "Mozilla/5.0 (argus research)"}
URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
       "?period1=0&period2=9999999999&interval=1d")


def fetch(symbol: str) -> list:
    req = urllib.request.Request(
        URL.format(sym=urllib.parse.quote(symbol)), headers=UA)
    data = json.load(urllib.request.urlopen(req, timeout=60))
    result = data["chart"]["result"][0]
    stamps = result["timestamp"]
    q = result["indicators"]["quote"][0]
    rows = []
    for i, ts in enumerate(stamps):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        # Yahoo leaves holidays and halts as nulls; a bar without a close
        # is not a bar.
        if None in (o, h, l, c):
            continue
        rows.append({
            "symbol": symbol, "timeframe": "1d",
            "time": datetime.datetime.fromtimestamp(
                ts, datetime.timezone.utc).isoformat(),
            "open": o, "high": h, "low": l, "close": c,
            "tick_volume": (q.get("volume") or [None] * len(stamps))[i],
        })
    return rows


def main() -> None:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    for symbol, tracks in INDICES.items():
        try:
            rows = fetch(symbol)
        except Exception as e:
            print(f"{symbol}: FAILED {type(e).__name__}: {str(e)[:120]}")
            continue
        for i in range(0, len(rows), CHUNK):
            supabase.insert("market_candles", rows[i:i + CHUNK],
                            on_conflict="symbol,timeframe,time")
        print(f"{symbol} (tracks {tracks}): {len(rows)} daily bars  "
              f"{rows[0]['time'][:10]} -> {rows[-1]['time'][:10]}")


if __name__ == "__main__":
    main()
