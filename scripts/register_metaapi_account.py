"""One-off: register the MT5 demo account with MetaApi via their API.

Reads the [mt5] block from config/settings.toml (login, password, server) and
creates the account in the MetaApi cloud, printing the account_id to put into
[metaapi] account_id. Requires METAAPI_TOKEN (or [metaapi] token).

Run once:  .venv/bin/python scripts/register_metaapi_account.py
"""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402

try:
    from metaapi_cloud_sdk import MetaApi
except ImportError:
    sys.exit("MetaApi SDK missing — run: .venv/bin/pip install metaapi-cloud-sdk")


async def register() -> None:
    settings = config.load()
    mt5_cfg = settings.get("mt5", {})
    metaapi_cfg = settings.get("metaapi", {})
    token = os.environ.get("METAAPI_TOKEN", metaapi_cfg.get("token", ""))

    login = str(mt5_cfg.get("account") or "")
    password = mt5_cfg.get("password") or os.environ.get("MT5_PASSWORD", "")
    server = mt5_cfg.get("server") or ""

    if not token:
        sys.exit("Set METAAPI_TOKEN (or [metaapi] token in config/settings.toml) first.")
    if not login or not password or not server:
        sys.exit("Fill in [mt5] account/password/server in config/settings.toml first.")

    api = MetaApi(token)

    # Reuse an existing registration if one matches this login
    existing = await api.metatrader_account_api.get_accounts_with_infinite_scroll_pagination()
    for acc in existing:
        if str(acc.login) == login:
            print(f"already registered: account_id = {acc.id} (state {acc.state})")
            return

    account = await api.metatrader_account_api.create_account({
        "name": "argus demo",
        "type": "cloud",
        "login": login,
        "password": password,
        "server": server,
        "platform": "mt5",
        "magic": 20260806,
    })
    print(f"registered: account_id = {account.id}")
    print("→ put this into [metaapi] account_id in config/settings.toml")


if __name__ == "__main__":
    asyncio.run(register())
