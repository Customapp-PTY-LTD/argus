"""MetaApi broker client — the execution layer.

Until Stage 3 shows a defensible edge, only humans pull the trigger (via
`python -m argus trade ...`); Stage 4's decision engine will drive this same
class. Demo-only is enforced at connect() — not by configuration discipline,
by code.

Imports the MetaApi SDK lazily so the heartbeat service stays stdlib-only.
"""


import asyncio
import time
from datetime import datetime, timezone

# One live quote attempt, then candles. 8 retries over ~45s never produced a
# quote in the 2026-12-22 probe, and each miss is a NotFound on MetaApi's books.
QUOTE_WAIT_S = 8.0
QUOTE_BACKOFF_S = 300.0     # after a miss, go straight to candles this long
CANDLE_MAX_AGE_S = 120.0    # a 1m candle older than this is not a price


class BrokerError(RuntimeError):
    pass


class MetaApiBroker:
    def __init__(self, token: str, account_id: str, clock=time.monotonic,
                 utcnow=lambda: datetime.now(timezone.utc)):
        if not token or not account_id:
            raise BrokerError("MetaApi token/account_id missing — see [metaapi] in config/settings.toml")
        self._token = token
        self._account_id = account_id
        self._connection = None
        self._account = None
        self.account_currency = None
        self._clock = clock
        self._utcnow = utcnow
        self._quote_retry_at: dict = {}   # symbol -> monotonic time to retry live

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
        """A {bid, ask, ...} quote for `symbol`.

        The live quote stream stopped answering on 2026-11-20: MetaApi's
        get_symbol_price raises "Specified symbol price not found" for every
        index on this account, with or without a kept subscription and after
        8 retries (probe 2026-12-22), while the 1m candles from the
        historical API stayed live. Every pilot attempt died there. So: try
        the live quote ONCE, and when it is missing fall back to a quote
        built from the newest 1m candle (see _candle_quote), and for the next
        QUOTE_BACKOFF_S skip the live call so a dead stream costs no time
        and adds no NotFound errors to MetaApi's per-key counters. Any other
        error is raised unchanged. A synthetic quote carries
        "synthetic": True."""
        conn = self._require_connection()
        live_error = None
        if self._clock() >= self._quote_retry_at.get(symbol, 0.0):
            try:
                quote = await asyncio.wait_for(
                    conn.get_symbol_price(symbol, True), QUOTE_WAIT_S)
                self._quote_retry_at.pop(symbol, None)
                return quote
            except Exception as exc:  # noqa: BLE001 - narrowed just below
                if not (isinstance(exc, (asyncio.TimeoutError, TimeoutError))
                        or "price not found" in str(exc).lower()):
                    raise
                self._quote_retry_at[symbol] = self._clock() + QUOTE_BACKOFF_S
                live_error = exc
        return await self._candle_quote(symbol, live_error)

    async def _candle_quote(self, symbol: str, live_error) -> dict:
        """A quote from the newest 1m candle: bid = its close (MT5 candles
        are built on bids), ask = close + the candle's own spread. Refused
        when the candle is older than CANDLE_MAX_AGE_S, so a closed market
        or a dead feed never trades on a stale price."""
        why = ("no live quote" if live_error is None
               else f"no live quote ({type(live_error).__name__})")
        candles = await self.recent_candles(symbol, "1m", 2)
        if not candles:
            raise BrokerError(
                f"Specified symbol price not found: {why} for {symbol} and "
                f"no 1m candle either")
        last = candles[-1]
        stamp = last.get("time")
        if isinstance(stamp, str):
            stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        age = (self._utcnow() - stamp).total_seconds() if stamp else None
        if age is None or age > CANDLE_MAX_AGE_S:
            raise BrokerError(
                f"Specified symbol price not found: {why} for {symbol} and "
                f"the newest 1m candle is "
                f"{'of unknown age' if age is None else f'{age:.0f}s old'} "
                f"(market closed or feed down)")
        spec = await self.symbol_spec(symbol)
        digits = int(spec.get("digits", 2))
        point = float(spec.get("point") or 10 ** -digits)
        bid = round(float(last["close"]), digits)
        ask = round(bid + float(last.get("spread") or 0) * point, digits)
        return {"symbol": symbol, "bid": bid, "ask": ask, "time": stamp,
                "synthetic": True, "source": "1m candle close"}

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
