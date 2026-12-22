"""The broker's price lookup when MetaApi's live quote stream is down.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: the connection and account are in-memory fakes.

Background: from 2026-11-20 every get_symbol_price call raised "Specified
symbol price not found" (probe 2026-12-22: all three indices, with a kept
subscription, after 8 retries) while the 1m candles stayed live, so every pilot
attempt died before the critic. MetaApiBroker.price now tries the live quote
once, falls back to the newest fresh 1m candle, and stops asking the dead
stream for a while.
"""

import asyncio
import datetime
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus.broker import metaapi_client  # noqa: E402
from argus.broker.metaapi_client import BrokerError, MetaApiBroker  # noqa: E402

NOW = datetime.datetime(2026, 12, 22, 9, 7, 0, tzinfo=datetime.timezone.utc)


class NotFoundException(Exception):
    """Stands in for metaapi_cloud_sdk's NotFoundException."""


class FakeConn:
    def __init__(self, live):
        self.live = live            # a quote dict, an Exception, or "hang"
        self.calls = []

    async def get_symbol_price(self, symbol, keep_subscription=False):
        self.calls.append((symbol, keep_subscription))
        if self.live == "hang":
            await asyncio.sleep(30)
        if isinstance(self.live, Exception):
            raise self.live
        return self.live

    async def get_symbol_specification(self, symbol):
        return {"symbol": symbol, "digits": 2, "point": 0.01}


class FakeAccount:
    def __init__(self, candles):
        self.candles = candles
        self.calls = 0

    async def get_historical_candles(self, symbol, timeframe, start, limit):
        self.calls += 1
        return self.candles


def candle(age_s, close=7341.42, spread=40, as_text=False):
    stamp = NOW - datetime.timedelta(seconds=age_s)
    return {"symbol": "US500m", "time": stamp.isoformat() if as_text else stamp,
            "open": close - 0.3, "high": close + 0.5, "low": close - 1.0,
            "close": close, "spread": spread, "timeframe": "1m"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def broker_with(live, candles, clock=None):
    b = MetaApiBroker("tok", "acct-12345678", clock=clock or Clock(),
                      utcnow=lambda: NOW)
    b._connection = FakeConn(live)
    b._account = FakeAccount(candles)
    return b


NOT_FOUND = NotFoundException("Specified symbol price not found (abc)")


class LiveQuote(unittest.IsolatedAsyncioTestCase):
    async def test_a_live_quote_is_returned_untouched_and_candles_unused(self):
        live = {"symbol": "US500m", "bid": 7341.1, "ask": 7341.5}
        b = broker_with(live, [candle(10)])
        self.assertEqual(await b.price("US500m"), live)
        self.assertEqual(b._connection.calls, [("US500m", True)])   # kept subscription
        self.assertEqual(b._account.calls, 0)

    async def test_any_other_error_is_raised_unchanged_with_no_fallback(self):
        b = broker_with(RuntimeError("boom"), [candle(10)])
        with self.assertRaises(RuntimeError):
            await b.price("US500m")
        self.assertEqual(b._account.calls, 0)
        # and it does not start the backoff: the next call asks the live feed again
        with self.assertRaises(RuntimeError):
            await b.price("US500m")
        self.assertEqual(len(b._connection.calls), 2)


class CandleFallback(unittest.IsolatedAsyncioTestCase):
    async def test_a_missing_quote_falls_back_to_the_fresh_candle(self):
        b = broker_with(NOT_FOUND, [candle(70), candle(45)])
        q = await b.price("US500m")
        self.assertTrue(q["synthetic"])
        self.assertEqual(q["bid"], 7341.42)                 # the candle's close
        self.assertAlmostEqual(q["ask"], 7341.82)           # + 40 points x 0.01
        self.assertEqual(q["symbol"], "US500m")

    async def test_the_quote_shape_matches_what_the_pilot_reads(self):
        q = await broker_with(NOT_FOUND, [candle(5)]).price("US500m")
        for key in ("bid", "ask"):
            self.assertIsInstance(float(q[key]), float)
        self.assertGreaterEqual(q["ask"], q["bid"])

    async def test_a_zero_spread_candle_gives_bid_equal_ask(self):
        q = await broker_with(NOT_FOUND, [candle(5, spread=0)]).price("US500m")
        self.assertEqual(q["ask"], q["bid"])

    async def test_a_hung_live_quote_times_out_then_uses_the_candle(self):
        original = metaapi_client.QUOTE_WAIT_S
        metaapi_client.QUOTE_WAIT_S = 0.05
        try:
            q = await broker_with("hang", [candle(20)]).price("US500m")
        finally:
            metaapi_client.QUOTE_WAIT_S = original
        self.assertTrue(q["synthetic"])

    async def test_an_iso_text_candle_time_is_read(self):
        q = await broker_with(NOT_FOUND, [candle(30, as_text=True)]).price("US500m")
        self.assertTrue(q["synthetic"])

    async def test_a_stale_candle_is_not_a_price(self):
        # market closed / feed down: the newest candle is 400s old
        b = broker_with(NOT_FOUND, [candle(400)])
        with self.assertRaises(BrokerError) as ctx:
            await b.price("US500m")
        self.assertIn("price not found", str(ctx.exception))   # the report counts on this text
        self.assertIn("400s old", str(ctx.exception))

    async def test_the_age_limit_is_two_minutes(self):
        ok = await broker_with(NOT_FOUND, [candle(119)]).price("US500m")
        self.assertTrue(ok["synthetic"])
        with self.assertRaises(BrokerError):
            await broker_with(NOT_FOUND, [candle(121)]).price("US500m")

    async def test_no_candle_at_all_is_an_error(self):
        with self.assertRaises(BrokerError) as ctx:
            await broker_with(NOT_FOUND, []).price("US500m")
        self.assertIn("price not found", str(ctx.exception))


class Backoff(unittest.IsolatedAsyncioTestCase):
    async def test_after_a_miss_the_live_feed_is_not_asked_for_five_minutes(self):
        clock = Clock()
        b = broker_with(NOT_FOUND, [candle(20)], clock)
        await b.price("US500m")
        clock.t += 60
        await b.price("US500m")
        clock.t += 200
        await b.price("US500m")
        self.assertEqual(len(b._connection.calls), 1)       # only the first call went live
        self.assertEqual(b._account.calls, 3)

    async def test_after_the_backoff_the_live_feed_is_tried_again(self):
        clock = Clock()
        b = broker_with(NOT_FOUND, [candle(20)], clock)
        await b.price("US500m")
        clock.t += metaapi_client.QUOTE_BACKOFF_S + 1
        await b.price("US500m")
        self.assertEqual(len(b._connection.calls), 2)

    async def test_a_recovered_stream_ends_the_fallback_at_once(self):
        clock = Clock()
        b = broker_with(NOT_FOUND, [candle(20)], clock)
        await b.price("US500m")
        live = {"symbol": "US500m", "bid": 7300.0, "ask": 7300.4}
        b._connection.live = live
        clock.t += metaapi_client.QUOTE_BACKOFF_S + 1
        self.assertEqual(await b.price("US500m"), live)
        self.assertEqual(await b.price("US500m"), live)     # no backoff left behind
        self.assertEqual(len(b._connection.calls), 3)

    async def test_the_backoff_is_per_symbol(self):
        b = broker_with(NOT_FOUND, [candle(20)])
        await b.price("US500m")
        await b.price("US30m")
        self.assertEqual([c[0] for c in b._connection.calls], ["US500m", "US30m"])


if __name__ == "__main__":
    unittest.main()
