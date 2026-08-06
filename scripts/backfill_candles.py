"""One-off: seed market_candles with history from MetaApi.

Pulls up to 1000 one-minute candles (~16 hours) and 1000 one-hour candles
(~6 weeks) per watched instrument, so Stage 3 backtesting starts with a
real dataset instead of waiting for the runner to accumulate one.

Run:  .venv/bin/python scripts/backfill_candles.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

try:
    from metaapi_cloud_sdk import MetaApi
except ImportError:
    sys.exit("MetaApi SDK missing — run: .venv/bin/pip install metaapi-cloud-sdk")

TIMEFRAMES = [("1m", 1000), ("1h", 1000)]
CHUNK = 500


async def main() -> None:
    settings = config.load()
    supabase = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    rules = supabase.select_one("risk_settings", {"id": 1}, "instruments") or {}
    instruments = rules.get("instruments") or []
    if not instruments:
        sys.exit("no instruments in risk_settings")

    api = MetaApi(settings["metaapi"]["token"])
    account = await api.metatrader_account_api.get_account(
        settings["metaapi"]["account_id"])

    total = 0
    for symbol in instruments:
        for timeframe, limit in TIMEFRAMES:
            candles = await account.get_historical_candles(symbol, timeframe, None, limit)
            rows = []
            for c in candles or []:
                time_value = c.get("time")
                if hasattr(time_value, "isoformat"):
                    time_value = time_value.isoformat()
                rows.append({
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "time": time_value,
                    "open": c.get("open"),
                    "high": c.get("high"),
                    "low": c.get("low"),
                    "close": c.get("close"),
                    "tick_volume": c.get("tickVolume"),
                })
            for i in range(0, len(rows), CHUNK):
                supabase.insert("market_candles", rows[i:i + CHUNK],
                                on_conflict="symbol,timeframe,time")
            total += len(rows)
            print(f"{symbol} {timeframe}: {len(rows)} candles")
    print(f"backfill complete: {total} candles")


if __name__ == "__main__":
    asyncio.run(main())
