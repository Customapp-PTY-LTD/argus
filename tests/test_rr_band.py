"""Reward:risk band: the target is 2x-5x the stop, scaled by conviction.

User, 2026-10-28: "it's using 1.5 rate, I want minimum 2 max 5". The stop is
left as configured; only the target moves, and the critic refuses anything
outside the band.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: broker and database are fakes, the critic's review is patched.
"""

import asyncio
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import critic, pilot  # noqa: E402
from argus.pilot import SCOUT_MIN_SCORE, exits_for, target_ratio  # noqa: E402

# The live per-instrument stops (decision log 2026-09-14); targets were 1.5x.
POINT_EXITS = {
    "US30m": {"sl": 211.0, "tp": 316.0},
    "USTECm": {"sl": 193.0, "tp": 290.0},
    "US500m": {"sl": 26.0, "tp": 39.0},
}
RULES = {"point_exits": POINT_EXITS, "default_sl_pct": 0.5, "default_tp_pct": 0.75}


class TargetRatioTests(unittest.TestCase):
    def test_weakest_tradable_conviction_gets_the_minimum(self):
        self.assertEqual(target_ratio(SCOUT_MIN_SCORE, SCOUT_MIN_SCORE), 2.0)

    def test_full_conviction_gets_the_maximum(self):
        self.assertEqual(target_ratio(1.0, SCOUT_MIN_SCORE), 5.0)

    def test_scales_linearly_between(self):
        # 0.35 -> 2, 1.0 -> 5: the midpoint of the span is 3.5.
        self.assertEqual(target_ratio(0.675, SCOUT_MIN_SCORE), 3.5)

    def test_direction_does_not_matter(self):
        self.assertEqual(target_ratio(-0.8, 0.35), target_ratio(0.8, 0.35))

    def test_out_of_range_clamps_into_the_band(self):
        self.assertEqual(target_ratio(0.1, 0.35), 2.0)
        self.assertEqual(target_ratio(1.7, 0.35), 5.0)
        self.assertEqual(target_ratio(None, 0.35), 2.0)
        self.assertEqual(target_ratio(0.9, 1.0), 2.0)   # degenerate floor


class ExitsForTests(unittest.TestCase):
    def test_stop_is_unchanged_and_target_is_ratio_times_stop(self):
        sl, tp = exits_for(RULES, "US30m", "long", 50000.0, 2, ratio=2.0)
        self.assertEqual(sl, 50000.0 - 211.0)
        self.assertEqual(tp, 50000.0 + 422.0)

    def test_short_mirrors(self):
        sl, tp = exits_for(RULES, "US30m", "short", 50000.0, 2, ratio=5.0)
        self.assertEqual(sl, 50000.0 + 211.0)
        self.assertEqual(tp, 50000.0 - 1055.0)

    def test_percent_fallback_uses_the_stop_percent(self):
        sl, tp = exits_for({"default_sl_pct": 0.5}, "DE40", "long", 20000.0, 2, ratio=3.0)
        self.assertEqual(sl, 19900.0)
        self.assertEqual(tp, 20300.0)      # 3 x 0.5% above

    def test_without_a_ratio_the_configured_target_is_used(self):
        sl, tp = exits_for(RULES, "US30m", "long", 50000.0, 2)
        self.assertEqual((sl, tp), (50000.0 - 211.0, 50000.0 + 316.0))


class RrBandCriticTests(unittest.TestCase):
    PRICE = 50000.0

    def _finding(self, stop_pts, target_pts):
        return critic._rr_band(self.PRICE, self.PRICE - stop_pts, self.PRICE + target_pts)

    def test_the_old_one_and_a_half_is_now_blocked(self):
        f = self._finding(211, 316.5)
        self.assertIsNotNone(f)
        self.assertTrue(f.blocking)
        self.assertEqual(f.check, "rr_band")

    def test_edges_pass(self):
        self.assertIsNone(self._finding(100, 200))
        self.assertIsNone(self._finding(100, 500))

    def test_beyond_the_maximum_is_blocked(self):
        self.assertTrue(self._finding(100, 520).blocking)

    def test_price_rounding_at_the_edge_is_not_a_veto(self):
        self.assertIsNone(self._finding(26, 51.99))     # 1.9996x
        self.assertIsNone(self._finding(26, 130.01))    # 5.0004x

    def test_inverted_is_left_to_inverted_rr(self):
        self.assertIsNone(self._finding(100, 80))
        self.assertIsNotNone(critic._inverted_rr(self.PRICE, self.PRICE - 100, self.PRICE + 80))

    def test_every_conviction_on_every_instrument_lands_inside_the_band(self):
        # The invariant that matters: whatever exits_for hands the critic
        # (after digit rounding) the critic accepts.
        price = {"US30m": 50123.45, "USTECm": 25012.3, "US500m": 6890.12}
        for symbol in POINT_EXITS:
            for side in ("long", "short"):
                for step in range(0, 66):
                    score = SCOUT_MIN_SCORE + step / 100
                    ratio = target_ratio(score, SCOUT_MIN_SCORE)
                    sl, tp = exits_for(RULES, symbol, side, price[symbol], 2, ratio=ratio)
                    self.assertIsNone(
                        critic._rr_band(price[symbol], sl, tp),
                        f"{symbol} {side} score {score:.2f} ratio {ratio}")


class FakeSupabase:
    def __init__(self):
        self.rows = []

    def select(self, *a, **k):
        return []

    def select_one(self, *a, **k):
        return {}

    def insert(self, table, row):
        self.rows.append((table, row))

    def update(self, *a, **k):
        pass


class FakeBroker:
    account_currency = "ZAR"

    def __init__(self):
        self.order = None

    async def positions(self):
        return []

    async def symbol_spec(self, symbol):
        return {"minVolume": 0.01, "volumeStep": 0.01, "digits": 2, "contractSize": 1}

    async def price(self, symbol):
        return {"ask": 50000.0, "bid": 50000.0}

    async def account_information(self):
        return {"equity": 8453.0}

    async def market_order(self, symbol, side, lots, sl, tp):
        self.order = (symbol, side, lots, sl, tp)
        return {"positionId": "p1"}

    async def get_position(self, position_id):
        return {"openPrice": 50000.0}


class ConsiderTests(unittest.IsolatedAsyncioTestCase):
    async def _trade(self, score, **rule_overrides):
        rules = {"pilot_enabled": True, "pilot_min_score": 0.5, "instruments": ["US30m"],
                 "point_exits": POINT_EXITS, "guard_mode": "learn", **rule_overrides}
        signal = {"id": 1, "symbol": "US30m", "score": score, "summary": "s",
                  "indicators": {}}
        broker, db = FakeBroker(), FakeSupabase()
        with mock.patch.object(pilot.critic, "review_trade", return_value=[]):
            opened = await pilot.consider(broker, db, rules, signal)
        return opened, broker, db

    @staticmethod
    def _ratio(order):
        _, side, _, sl, tp = order
        return abs(tp - 50000.0) / abs(50000.0 - sl)

    async def test_a_scout_trade_gets_the_minimum(self):
        opened, broker, _ = await self._trade(0.35)     # below the 0.50 bar, at the scout floor
        self.assertTrue(opened)
        self.assertAlmostEqual(self._ratio(broker.order), 2.0, places=1)

    async def test_full_conviction_gets_the_maximum(self):
        opened, broker, _ = await self._trade(-1.0)
        self.assertTrue(opened)
        self.assertEqual(broker.order[1], "short")
        self.assertAlmostEqual(self._ratio(broker.order), 5.0, places=1)

    async def test_without_scouts_the_money_bar_is_the_floor(self):
        opened, broker, _ = await self._trade(0.50, scout_enabled=False)
        self.assertTrue(opened)
        self.assertAlmostEqual(self._ratio(broker.order), 2.0, places=1)

    async def test_the_trade_record_says_what_ratio_it_took(self):
        _, _, db = await self._trade(1.0)
        reasons = [row["reason"] for table, row in db.rows if table == "trades"]
        self.assertEqual(len(reasons), 1)
        self.assertIn("target 5.0x stop", reasons[0])


if __name__ == "__main__":
    unittest.main()
