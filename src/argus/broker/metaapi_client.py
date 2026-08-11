"""MetaApi broker client — the execution layer.

Until Stage 3 shows a defensible edge, only humans pull the trigger (via
`python -m argus trade ...`); Stage 4's decision engine will drive this same
class. Demo-only is enforced at connect() — not by configuration discipline,
by code.

Imports the MetaApi SDK lazily so the heartbeat service stays stdlib-only.
"""


class BrokerError(RuntimeError):
    pass


class MetaApiBroker:
    def __init__(self, token: str, account_id: str):
        if not token or not account_id:
            raise BrokerError("MetaApi token/account_id missing — see [metaapi] in config/settings.toml")
        self._token = token
        self._account_id = account_id
        self._connection = None
        self._account = None
        self.account_currency = None

    async def connect(self) -> dict:
        """Deploy if needed, connect, sync, and verify DEMO. Returns account info."""
        try:
            from metaapi_cloud_sdk import MetaApi
        except ImportError as e:
            raise BrokerError("MetaApi SDK missing — run: .venv/bin/pip install metaapi-cloud-sdk") from e

        api = MetaApi(self._token)
        account = await api.metatrader_account_api.get_account(self._account_id)
        if account.state != "DEPLOYED":
            await account.deploy()
        await account.wait_connected()
        self._account = account

        self._connection = account.get_rpc_connection()
        await self._connection.connect()
        await self._connection.wait_synchronized()

        info = await self._connection.get_account_information()
        if info.get("type") != "ACCOUNT_TRADE_MODE_DEMO":
            raise BrokerError("REFUSING: not a DEMO account. argus never touches real money.")
        self.account_currency = info.get("currency")
        return info

    def _require_connection(self):
        if self._connection is None:
            raise BrokerError("not connected — call connect() first")
        return self._connection

    async def account_information(self) -> dict:
        return await self._require_connection().get_account_information()

    async def price(self, symbol: str) -> dict:
        return await self._require_connection().get_symbol_price(symbol)

    async def symbol_spec(self, symbol: str) -> dict:
        return await self._require_connection().get_symbol_specification(symbol)

    async def market_order(self, symbol: str, side: str, lots: float,
                           stop_loss: float | None = None,
                           take_profit: float | None = None) -> dict:
        """SL/TP are absolute prices; the broker enforces them server-side,
        so the exit fires even when nothing of ours is running."""
        conn = self._require_connection()
        if side == "long":
            return await conn.create_market_buy_order(symbol, lots, stop_loss, take_profit)
        if side == "short":
            return await conn.create_market_sell_order(symbol, lots, stop_loss, take_profit)
        raise BrokerError(f"side must be long|short, got {side!r}")

    async def get_position(self, position_id) -> dict:
        return await self._require_connection().get_position(str(position_id))

    async def positions(self) -> list:
        return await self._require_connection().get_positions()

    async def modify_position(self, position_id, stop_loss=None,
                              take_profit=None):
        """Move a live position's exits (e.g. breakeven-lock a winner)."""
        conn = self._require_connection()
        return await conn.modify_position(str(position_id), stop_loss, take_profit)

    async def close_position(self, position_id) -> dict:
        return await self._require_connection().close_position(str(position_id))

    async def recent_candles(self, symbol: str, timeframe: str, limit: int = 2) -> list:
        """Latest candles via the historical market-data API (works without
        a market-watch subscription, unlike the RPC get_candle)."""
        if self._account is None:
            raise BrokerError("not connected — call connect() first")
        return await self._account.get_historical_candles(symbol, timeframe, None, limit)

    async def closing_deal(self, position_id) -> dict:
        """Realized result of a closed position: {profit, price} summed/last
        over the position's closing deals (profit includes commission+swap)."""
        conn = self._require_connection()
        history = await conn.get_deals_by_position(str(position_id))
        deals = history.get("deals", history) if isinstance(history, dict) else history
        profit = 0.0
        price = None
        for deal in deals or []:
            if deal.get("entryType") == "DEAL_ENTRY_OUT":
                profit += float(deal.get("profit", 0)) \
                    + float(deal.get("commission", 0)) \
                    + float(deal.get("swap", 0))
                price = deal.get("price", price)
        return {"profit": round(profit, 2), "price": price}
