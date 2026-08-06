"""Stage 1 proof script — OANDA v20 path. Runs from ANY machine; the practice
host is enforced in code (the client refuses the live host).

Proves the pipe end to end, per control/stage-gates.md:
  1. connect to the OANDA PRACTICE account
  2. pull a live EUR_USD price
  3. (only with --test-trade) buy 100 units and close the position
  4. push an account snapshot + connection flags to Supabase, so the
     admin portal's tiles flip from "awaiting connection" to live numbers

One-time setup:
  1. Sign up for a free practice account at oanda.com
  2. In the OANDA dashboard: Manage API Access -> generate a token
  3. Put the token in [oanda] in config/settings.toml (or OANDA_TOKEN env);
     account_id is optional — the token's first account is used if omitted

Run:
  .venv/bin/python scripts/stage1_oanda_probe.py               (connect + price)
  .venv/bin/python scripts/stage1_oanda_probe.py --test-trade  (also trade + close)
"""

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.broker.oanda_client import OandaClient, PRACTICE_HOST  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

INSTRUMENT = "EUR_USD"
TEST_UNITS = 100  # ≈ 0.001 lots — the smallest meaningful probe


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    parser = argparse.ArgumentParser(description="argus Stage 1: OANDA connection probe")
    parser.add_argument("--test-trade", action="store_true",
                        help="buy 100 units EUR_USD and close the position")
    args = parser.parse_args()

    settings = config.load()
    oanda_cfg = settings.get("oanda", {})
    token = os.environ.get("OANDA_TOKEN", oanda_cfg.get("token", ""))
    if not token:
        sys.exit("Fill in [oanda] token in config/settings.toml (or set OANDA_TOKEN).")

    # The client itself refuses a live host; default is the practice host.
    client = OandaClient(
        token,
        account_id=oanda_cfg.get("account_id", ""),
        host=oanda_cfg.get("host", PRACTICE_HOST),
    )

    # 1. Connect + account summary
    summary = client.account_summary()
    currency = summary.get("currency", "?")
    balance = float(summary.get("balance", 0))
    nav = float(summary.get("NAV", 0))
    broker_label = f"OANDA practice ({client.account_id})"
    print(f"connected: {client.account_id} [{broker_label}]")
    print(f"account:   {currency} balance={balance:,.2f} NAV={nav:,.2f} (PRACTICE)")

    # 2. Live price
    price = client.price(INSTRUMENT)
    print(f"price:     {INSTRUMENT} bid={price['bid']} ask={price['ask']} tradeable={price['tradeable']}")

    # 3. Optional test trade
    if args.test_trade:
        fill = client.market_order(INSTRUMENT, TEST_UNITS)
        print(f"opened:    {TEST_UNITS} units {INSTRUMENT} @ {fill.get('price')} (tx {fill.get('id')})")
        time.sleep(1)
        close = client.close_position(INSTRUMENT, long_side=True)
        close_tx = close.get("longOrderFillTransaction", {})
        print(f"closed:    {INSTRUMENT} @ {close_tx.get('price')} pl={close_tx.get('pl')}")

    # 4. Report to the shared DB — the portal lights up from this
    summary = client.account_summary()  # re-read post-trade
    supabase = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    supabase.insert("account_snapshots", {
        "currency": summary.get("currency"),
        "balance": float(summary.get("balance", 0)),
        "equity": float(summary.get("NAV", 0)),
        "margin_used": float(summary.get("marginUsed", 0)),
        "open_pnl": float(summary.get("unrealizedPL", 0)),
        "today_pnl": 0,
        "broker": broker_label,
    })
    supabase.update("bot_status", {"id": 1}, {
        "broker_connected": True,
        "broker": broker_label,
        "updated_at": utc_now(),
    })
    print("snapshot pushed — check the portal: tiles should show live numbers.")
    print("STAGE 1 PROBE PASSED" + (" (with test trade)" if args.test_trade else " (connection only)"))


if __name__ == "__main__":
    main()
