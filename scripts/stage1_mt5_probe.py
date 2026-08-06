"""Stage 1 proof script — run ON the Windows machine/VPS where MT5 lives.

Proves the pipe end to end, per control/stage-gates.md:
  1. connect to the MT5 terminal and log in to the DEMO account
  2. pull a live tick
  3. (only with --test-trade) place a 0.01-lot EURUSD order and close it
  4. push an account snapshot + connection flags to Supabase, so the
     admin portal's tiles flip from "awaiting MT5" to live numbers

Setup on the Windows box:
  - install MetaTrader 5 terminal, log in to the broker DEMO account once
  - install Python 3.11+ and:  pip install MetaTrader5
  - clone this repo, copy config/settings.example.toml -> config/settings.toml,
    fill in [mt5] account/server and [supabase] url/service_role_key
  - set the MT5_PASSWORD environment variable
  - run:  python scripts/stage1_mt5_probe.py            (connect + tick only)
          python scripts/stage1_mt5_probe.py --test-trade  (also trade + close)

Hard rule enforced below: refuses to run against anything but a demo account.
"""

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

try:
    import MetaTrader5 as mt5
except ImportError:
    sys.exit(
        "MetaTrader5 package not available. It only installs on Windows "
        "(pip install MetaTrader5) — run this script on the machine that "
        "hosts the MT5 terminal. See control/open-questions.md (hosting)."
    )

SYMBOL = "EURUSD"
TEST_LOTS = 0.01


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    parser = argparse.ArgumentParser(description="argus Stage 1: MT5 demo connection probe")
    parser.add_argument("--test-trade", action="store_true",
                        help="place and immediately close a 0.01-lot test trade")
    args = parser.parse_args()

    settings = config.load()
    mt5_cfg = settings.get("mt5", {})
    account = int(mt5_cfg.get("account") or 0)
    server = mt5_cfg.get("server") or ""
    password = os.environ.get("MT5_PASSWORD", "")
    if not account or not server or not password:
        sys.exit("Fill in [mt5] account/server in config/settings.toml and set MT5_PASSWORD.")

    # 1. Connect to the terminal + login
    if not mt5.initialize():
        sys.exit(f"mt5.initialize() failed: {mt5.last_error()} — is the MT5 terminal running?")
    if not mt5.login(account, password=password, server=server):
        mt5.shutdown()
        sys.exit(f"mt5.login() failed: {mt5.last_error()}")

    info = mt5.account_info()
    if info is None:
        mt5.shutdown()
        sys.exit(f"account_info() failed: {mt5.last_error()}")

    # Ground rule: demo only. Refuse anything else, loudly.
    if info.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        mt5.shutdown()
        sys.exit("REFUSING TO RUN: this is not a DEMO account. argus never touches real money.")

    print(f"connected: {info.login}@{info.server}  [{info.company}]")
    print(f"account:   {info.currency} balance={info.balance:,.2f} equity={info.equity:,.2f} (DEMO)")

    # 2. Live tick
    if not mt5.symbol_select(SYMBOL, True):
        print(f"warning: could not select {SYMBOL}: {mt5.last_error()}")
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        mt5.shutdown()
        sys.exit(f"no tick for {SYMBOL}: {mt5.last_error()}")
    print(f"tick:      {SYMBOL} bid={tick.bid} ask={tick.ask} at {datetime.fromtimestamp(tick.time)}")

    # 3. Optional test trade: open 0.01 lots, close immediately
    if args.test_trade:
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": SYMBOL,
            "volume": TEST_LOTS,
            "type": mt5.ORDER_TYPE_BUY,
            "price": tick.ask,
            "deviation": 20,
            "magic": 20260806,
            "comment": "argus stage1 probe",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        result = mt5.order_send(request)
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            mt5.shutdown()
            sys.exit(f"test order failed: retcode={result.retcode} {result.comment}")
        print(f"opened:    ticket={result.order} {TEST_LOTS} {SYMBOL} @ {result.price}")

        close_tick = mt5.symbol_info_tick(SYMBOL)
        close_request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": SYMBOL,
            "volume": TEST_LOTS,
            "type": mt5.ORDER_TYPE_SELL,
            "position": result.order,
            "price": close_tick.bid,
            "deviation": 20,
            "magic": 20260806,
            "comment": "argus stage1 probe close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        close_result = mt5.order_send(close_request)
        if close_result.retcode != mt5.TRADE_RETCODE_DONE:
            mt5.shutdown()
            sys.exit(f"CLOSE FAILED — close ticket {result.order} manually in the terminal! "
                     f"retcode={close_result.retcode} {close_result.comment}")
        print(f"closed:    ticket={result.order} @ {close_result.price}")

    # 4. Report to the shared DB — the portal lights up from this
    info = mt5.account_info()  # re-read (post-trade)
    client = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    client.insert("account_snapshots", {
        "currency": info.currency,
        "balance": info.balance,
        "equity": info.equity,
        "margin_used": info.margin,
        "open_pnl": info.profit,
        "today_pnl": 0,
        "broker": f"{info.company} ({info.server}, demo)",
    })
    client.update("bot_status", {"id": 1}, {
        "broker_connected": True,
        "broker": f"{info.company} ({info.server}, demo)",
        "updated_at": utc_now(),
    })
    print("snapshot pushed — check the portal: tiles should show live numbers.")

    mt5.shutdown()
    print("STAGE 1 PROBE PASSED" + (" (with test trade)" if args.test_trade else " (connection only)"))


if __name__ == "__main__":
    main()
