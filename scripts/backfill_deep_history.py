"""Deep history: page BACKWARDS through the broker's candle archive.

backfill_candles.py takes the most recent 1000 bars and stops, which is
~6 weeks of 1h data. The validation harness needs years, so this walks
back from the oldest bar it already has, 1000 at a time, until the broker
stops serving or it reaches STOP_AT.

How far back a CFD broker actually keeps a synthetic index is a question
only the broker can answer, so this asks rather than assumes, and prints
exactly where each symbol ran dry.

Run:  .venv/bin/python scripts/backfill_deep_history.py
"""

import asyncio
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

try:
    from metaapi_cloud_sdk import MetaApi
except ImportError:
    sys.exit("MetaApi SDK missing — run: .venv/bin/pip install metaapi-cloud-sdk")

TIMEFRAMES = ["1h", "1d"]
STOP_AT = datetime.datetime(2018, 1, 1, tzinfo=datetime.timezone.utc)
PAGE = 1000           # bars per request (MetaApi's ceiling)
CHUNK = 500           # rows per Supabase insert
MAX_PAGES = 120       # safety rail: ~120k bars per symbol/timeframe
PAUSE = 0.6           # seconds between requests, to stay under rate limits


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


async def main() -> None:
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    rules = supabase.select_one("risk_settings", {"id": 1}, "instruments") or {}
    instruments = rules.get("instruments") or []
    if not instruments:
        sys.exit("no instruments in risk_settings")

    api = MetaApi(settings["metaapi"]["token"])
    account = await api.metatrader_account_api.get_account(
        settings["metaapi"]["account_id"])

    for symbol in instruments:
        for timeframe in TIMEFRAMES:
            # Start from the oldest bar already stored, so repeat runs
            # extend the archive instead of refetching the same window.
            have = supabase.select("market_candles",
                                   {"symbol": symbol, "timeframe": timeframe},
                                   "time", order="time.asc", limit=1) or []
            cursor = None
            if have:
                cursor = datetime.datetime.fromisoformat(
                    have[0]["time"].replace("Z", "+00:00"))
            total = 0
            pages = 0
            oldest = cursor
            while pages < MAX_PAGES:
                try:
                    candles = await account.get_historical_candles(
                        symbol, timeframe, cursor, PAGE)
                except Exception as e:
                    print(f"  {symbol} {timeframe}: stopped on {type(e).__name__}: "
                          f"{str(e)[:120]}")
                    break
                if not candles:
                    print(f"  {symbol} {timeframe}: broker returned nothing "
                          f"before {cursor} — archive ends here")
                    break
                rows = [{
                    "symbol": symbol, "timeframe": timeframe,
                    "time": _iso(c.get("time")),
                    "open": c.get("open"), "high": c.get("high"),
                    "low": c.get("low"), "close": c.get("close"),
                    "tick_volume": c.get("tickVolume"),
                } for c in candles]
                for i in range(0, len(rows), CHUNK):
                    supabase.insert("market_candles", rows[i:i + CHUNK],
                                    on_conflict="symbol,timeframe,time")
                total += len(rows)
                pages += 1
                first = candles[0].get("time")
                if not hasattr(first, "isoformat"):
                    first = datetime.datetime.fromisoformat(
                        str(first).replace("Z", "+00:00"))
                # No progress means the broker is handing back the same page.
                if oldest is not None and first >= oldest:
                    print(f"  {symbol} {timeframe}: no further history before "
                          f"{first:%Y-%m-%d}")
                    break
                oldest = first
                cursor = first
                print(f"  {symbol} {timeframe}: page {pages:3d}  "
                      f"+{len(rows):4d}  back to {first:%Y-%m-%d}", flush=True)
                if first <= STOP_AT:
                    break
                await asyncio.sleep(PAUSE)
            print(f"{symbol} {timeframe}: {total} new bars, oldest now "
                  f"{oldest:%Y-%m-%d}" if oldest else
                  f"{symbol} {timeframe}: {total} new bars")


if __name__ == "__main__":
    asyncio.run(main())
