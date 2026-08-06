"""Stage 1 proof script — MetaApi cloud bridge path. Runs from ANY machine
(this Mac included): nobody hosts a MetaTrader terminal.

Proves the pipe end to end, per control/stage-gates.md:
  1. connect to the MT5 DEMO account through MetaApi (refuses non-demo)
  2. pull a live EURUSD price
  3. (only with --test-trade) place a 0.01-lot order and close it
  4. push an account snapshot + connection flags to Supabase, so the
     admin portal's tiles flip from "awaiting MT5" to live numbers

One-time setup:
  1. Open an MT5 DEMO account with your broker (HFM / Exness for ZAR)
  2. Sign up free at https://app.metaapi.cloud and add that MT5 account
     (login, password, server) — MetaApi shows an ACCOUNT ID once added
  3. pip install metaapi-cloud-sdk
  4. In config/settings.toml fill in [metaapi] account_id, and set the token
     via the METAAPI_TOKEN environment variable (or token= in the same block)

Run:
  python3 scripts/stage1_metaapi_probe.py               (connect + price only)
  python3 scripts/stage1_metaapi_probe.py --test-trade  (also trade + close)
"""

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

try:
    from metaapi_cloud_sdk import MetaApi
except ImportError:
    sys.exit("MetaApi SDK missing — run: pip install metaapi-cloud-sdk")

SYMBOL = "EURUSDm"  # Exness Standard suffixes symbols with 'm'
TEST_LOTS = 0.01


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def probe(do_test_trade: bool) -> None:
    settings = config.load()
    metaapi_cfg = settings.get("metaapi", {})
    token = os.environ.get("METAAPI_TOKEN", metaapi_cfg.get("token", ""))
    account_id = metaapi_cfg.get("account_id", "")
    if not token or not account_id:
        sys.exit(
            "Fill in [metaapi] account_id in config/settings.toml and set "
            "METAAPI_TOKEN (or token= in the same block)."
        )

    # 1. Connect through the cloud bridge
    api = MetaApi(token)
    account = await api.metatrader_account_api.get_account(account_id)
    if account.state != "DEPLOYED":
        print("deploying account on MetaApi (first run takes a minute)...")
        await account.deploy()
    await account.wait_connected()

    connection = account.get_rpc_connection()
    await connection.connect()
    await connection.wait_synchronized()

    info = await connection.get_account_information()

    # Ground rule: demo only. Refuse anything else, loudly.
    if info.get("type") != "ACCOUNT_TRADE_MODE_DEMO":
        sys.exit("REFUSING TO RUN: this is not a DEMO account. argus never touches real money.")

    broker_label = f"{info.get('broker', '?')} ({info.get('server', '?')}, demo via MetaApi)"
    print(f"connected: {info.get('login')}@{info.get('server')}  [{info.get('broker')}]")
    print(f"account:   {info.get('currency')} balance={info.get('balance'):,.2f} "
          f"equity={info.get('equity'):,.2f} (DEMO)")

    # 2. Live price
    price = await connection.get_symbol_price(SYMBOL)
    print(f"price:     {SYMBOL} bid={price.get('bid')} ask={price.get('ask')}")

    # 3. Optional test trade: open 0.01 lots, close immediately
    if do_test_trade:
        result = await connection.create_market_buy_order(SYMBOL, TEST_LOTS)
        position_id = result.get("positionId") or result.get("orderId")
        print(f"opened:    {TEST_LOTS} {SYMBOL} (position {position_id})")
        await asyncio.sleep(1)
        await connection.close_position(str(position_id))
        print(f"closed:    position {position_id}")

    # 4. Report to the shared DB — the portal lights up from this
    info = await connection.get_account_information()  # re-read post-trade
    client = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    client.insert("account_snapshots", {
        "currency": info.get("currency"),
        "balance": info.get("balance"),
        "equity": info.get("equity"),
        "margin_used": info.get("margin", 0),
        "open_pnl": round(info.get("equity", 0) - info.get("balance", 0), 2),
        "today_pnl": 0,
        "broker": broker_label,
    })
    client.update("bot_status", {"id": 1}, {
        "broker_connected": True,
        "broker": broker_label,
        "updated_at": utc_now(),
    })
    print("snapshot pushed — check the portal: tiles should show live numbers.")
    print("STAGE 1 PROBE PASSED" + (" (with test trade)" if do_test_trade else " (connection only)"))


def main() -> None:
    parser = argparse.ArgumentParser(description="argus Stage 1: MetaApi connection probe")
    parser.add_argument("--test-trade", action="store_true",
                        help="place and immediately close a 0.01-lot test trade")
    args = parser.parse_args()
    asyncio.run(probe(args.test_trade))


if __name__ == "__main__":
    main()
