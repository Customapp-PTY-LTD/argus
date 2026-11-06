"""Volatility-adaptive stop with constant rand risk.

A fixed per-instrument stop goes stale as volatility drifts: on 2026-11-06 the
30m range of US500m went 14 -> 24.5 pts and seven strong signals were refused
as stop_inside_noise against the 17 pt stop. The pilot now widens the stop to
the critic's floor and shrinks the size in proportion, so a full stop costs the
same rands as before.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: broker and database are fakes, the critic's review is patched.
"""

import math
import pathlib
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import critic, pilot  # noqa: E402
from argus.pilot import (  # noqa: E402
    SCOUT_MIN_SCORE, STOP_NOISE_MARGIN, exits_for, noise_floor_points,
    risk_scaled_lots, target_ratio)

POINT_EXITS = {
    "US30m": {"sl": 211.0, "tp": 316.0},
    "USTECm": {"sl": 193.0, "tp": 290.0},
    "US500m": {"sl": 17.0, "tp": 26.0},
}
MIN_ATR = 1.25
RULES = {"point_exits": POINT_EXITS, "default_sl_pct": 0.5, "default_tp_pct": 0.75,
         "critic_min_stop_atr": MIN_ATR}


def floor_for(noise, min_atr=MIN_ATR):
    return float(math.ceil(noise * min_atr * 1.10))


class NoiseFloorTests(unittest.TestCase):
    def test_margin_is_ten_percent(self):
        self.assertEqual(STOP_NOISE_MARGIN, 1.10)

    def test_floor_is_range_times_min_multiple_times_margin_rounded_up(self):
        # 24.5 x 1.25 x 1.10 = 33.69 -> 34
        self.assertEqual(noise_floor_points(RULES, 24.5), 34.0)
        self.assertIsInstance(noise_floor_points(RULES, 24.5), float)

    def test_the_code_default_multiple_is_used_when_the_setting_is_missing(self):
        self.assertEqual(noise_floor_points({}, 20.0), floor_for(20.0, 0.75))
        self.assertEqual(noise_floor_points({"critic_min_stop_atr": None}, 20.0),
                         floor_for(20.0, 0.75))

    def test_unknown_range_has_no_floor(self):
        self.assertIsNone(noise_floor_points(RULES, None))
        self.assertIsNone(noise_floor_points(RULES, 0))
        self.assertIsNone(noise_floor_points(RULES, 0.0))
        self.assertIsNone(noise_floor_points(RULES, -3.5))


class ExitsForNoiseTests(unittest.TestCase):
    PRICE = 6890.12

    def test_noise_below_the_configured_stop_changes_nothing(self):
        # 10 x 1.25 x 1.10 = 13.75 -> 14, under the configured 17.
        for side in ("long", "short"):
            for ratio in (None, 2.0, 3.3, 5.0):
                self.assertEqual(
                    exits_for(RULES, "US500m", side, self.PRICE, 2, ratio=ratio, noise=10.0),
                    exits_for(RULES, "US500m", side, self.PRICE, 2, ratio=ratio))

    def test_noise_exactly_at_the_configured_stop_changes_nothing(self):
        # floor == 17 is not above 17: no widening.
        noise = 17.0 / (MIN_ATR * 1.10) - 0.01
        self.assertEqual(noise_floor_points(RULES, noise), 17.0)
        self.assertEqual(
            exits_for(RULES, "US500m", "long", self.PRICE, 2, ratio=2.0, noise=noise),
            exits_for(RULES, "US500m", "long", self.PRICE, 2, ratio=2.0))

    def test_noise_above_widens_the_stop_and_the_target_is_ratio_times_it(self):
        sl_pts = floor_for(24.5)
        self.assertEqual(sl_pts, 34.0)
        for ratio in (2.0, 5.0):
            sl, tp = exits_for(RULES, "US500m", "long", self.PRICE, 2,
                               ratio=ratio, noise=24.5)
            self.assertEqual(sl, round(self.PRICE - sl_pts, 2))
            self.assertEqual(tp, round(self.PRICE + sl_pts * ratio, 2))
            sl, tp = exits_for(RULES, "US500m", "short", self.PRICE, 2,
                               ratio=ratio, noise=24.5)
            self.assertEqual(sl, round(self.PRICE + sl_pts, 2))
            self.assertEqual(tp, round(self.PRICE - sl_pts * ratio, 2))

    def test_the_stop_only_ever_widens(self):
        for noise in (0.5, 5.0, 12.0, 13.6, 13.7, 14.0, 24.5, 80.0):
            for side in ("long", "short"):
                sl, _ = exits_for(RULES, "US500m", side, self.PRICE, 2,
                                  ratio=2.0, noise=noise)
                self.assertGreaterEqual(abs(self.PRICE - sl) + 1e-9, 17.0)

    def test_without_a_ratio_the_configured_target_scales_with_the_stop(self):
        # 17 -> 34 doubles the stop, so the configured 26 pt target becomes 52.
        sl, tp = exits_for(RULES, "US500m", "long", 6890.0, 2, noise=24.5)
        self.assertEqual(sl, 6890.0 - 34.0)
        self.assertEqual(tp, 6890.0 + 52.0)

    def test_percent_fallback_ignores_noise(self):
        rules = {"default_sl_pct": 0.5, "critic_min_stop_atr": MIN_ATR}
        self.assertEqual(
            exits_for(rules, "DE40", "long", 20000.0, 2, ratio=3.0, noise=900.0),
            exits_for(rules, "DE40", "long", 20000.0, 2, ratio=3.0))
        # An instrument missing from point_exits takes the same path.
        self.assertEqual(
            exits_for(RULES, "DE40", "long", 20000.0, 2, ratio=3.0, noise=900.0),
            exits_for(RULES, "DE40", "long", 20000.0, 2, ratio=3.0))


class WidenedStopPassesTheCriticTests(unittest.TestCase):
    PRICES = {"US30m": 50123.45, "USTECm": 25012.3, "US500m": 6890.12}

    def test_every_widened_result_is_inside_the_rr_band(self):
        for symbol in POINT_EXITS:
            for side in ("long", "short"):
                for noise in (13.0, 24.5, 31.7, 60.0, 188.0, 260.0):
                    for step in range(0, 66, 5):
                        score = SCOUT_MIN_SCORE + step / 100
                        ratio = target_ratio(score, SCOUT_MIN_SCORE)
                        price = self.PRICES[symbol]
                        sl, tp = exits_for(RULES, symbol, side, price, 2,
                                           ratio=ratio, noise=noise)
                        self.assertIsNone(
                            critic._rr_band(price, sl, tp),
                            f"{symbol} {side} noise {noise} ratio {ratio}")

    def test_the_widened_stop_clears_stop_inside_noise_where_17_was_blocked(self):
        price = 6890.12
        db = mock.Mock()
        with mock.patch.object(critic, "horizon_minutes", return_value=30), \
                mock.patch.object(critic, "noise_scale", return_value=24.5):
            narrow, _ = exits_for(RULES, "US500m", "long", price, 2, ratio=2.0)
            wide, _ = exits_for(RULES, "US500m", "long", price, 2, ratio=2.0, noise=24.5)
            blocked = critic._stop_inside_noise(db, "US500m", price, narrow, MIN_ATR)
            self.assertIsNotNone(blocked)
            self.assertTrue(blocked.blocking)
            self.assertIsNone(critic._stop_inside_noise(db, "US500m", price, wide, MIN_ATR))


class NoNoiseIsTodaysBehaviourTests(unittest.TestCase):
    def test_noise_none_is_byte_identical_for_the_rr_band_fixtures(self):
        fixtures = {
            "US30m": {"sl": 211.0, "tp": 316.0},
            "USTECm": {"sl": 193.0, "tp": 290.0},
            "US500m": {"sl": 26.0, "tp": 39.0},
        }
        rules = {"point_exits": fixtures, "default_sl_pct": 0.5, "default_tp_pct": 0.75}
        sl, tp = exits_for(rules, "US30m", "long", 50000.0, 2, ratio=2.0, noise=None)
        self.assertEqual((sl, tp), (50000.0 - 211.0, 50000.0 + 422.0))
        sl, tp = exits_for(rules, "US30m", "short", 50000.0, 2, ratio=5.0, noise=None)
        self.assertEqual((sl, tp), (50000.0 + 211.0, 50000.0 - 1055.0))
        self.assertEqual(exits_for(rules, "US30m", "long", 50000.0, 2, noise=None),
                         (50000.0 - 211.0, 50000.0 + 316.0))
        self.assertEqual(
            exits_for({"default_sl_pct": 0.5}, "DE40", "long", 20000.0, 2, ratio=3.0, noise=None),
            (19900.0, 20300.0))
        price = {"US30m": 50123.45, "USTECm": 25012.3, "US500m": 6890.12}
        for symbol in fixtures:
            for side in ("long", "short"):
                for step in range(0, 66):
                    ratio = target_ratio(SCOUT_MIN_SCORE + step / 100, SCOUT_MIN_SCORE)
                    self.assertEqual(
                        exits_for(rules, symbol, side, price[symbol], 2, ratio=ratio, noise=None),
                        exits_for(rules, symbol, side, price[symbol], 2, ratio=ratio))


class RiskScaledLotsTests(unittest.TestCase):
    SPEC = {"minVolume": 0.14, "volumeStep": 0.01}
    RULES = {"lot_multiplier": 2}

    def test_unchanged_when_the_stop_was_not_widened(self):
        base = pilot.sized_lots(self.SPEC, self.RULES)
        self.assertEqual(base, 0.28)
        self.assertEqual(risk_scaled_lots(self.SPEC, self.RULES, 17.0, 17.0), base)
        self.assertEqual(risk_scaled_lots(self.SPEC, self.RULES, 17.0, 12.0), base)

    def test_halves_when_the_stop_doubles(self):
        self.assertEqual(risk_scaled_lots(self.SPEC, self.RULES, 17.0, 34.0), 0.14)

    def test_never_below_the_broker_minimum(self):
        self.assertEqual(risk_scaled_lots(self.SPEC, self.RULES, 17.0, 170.0), 0.14)
        self.assertEqual(risk_scaled_lots(self.SPEC, {}, 17.0, 34.0), 0.14)

    def test_never_above_the_unscaled_size(self):
        base = pilot.sized_lots(self.SPEC, self.RULES)
        for sl_pts in (17.0, 17.01, 17.5, 18.0, 25.5, 34.0, 100.0):
            self.assertLessEqual(risk_scaled_lots(self.SPEC, self.RULES, 17.0, sl_pts), base)

    def test_rounds_down_to_the_volume_step(self):
        spec = {"minVolume": 0.01, "volumeStep": 0.01}
        # base 1.00 (multiplier 100); 17 -> 34 is 0.50; 17 -> 26 is 0.6538 -> 0.65 not 0.66.
        rules = {"lot_multiplier": 100}
        self.assertEqual(pilot.sized_lots(spec, rules), 1.0)
        self.assertEqual(risk_scaled_lots(spec, rules, 17.0, 34.0), 0.5)
        self.assertEqual(risk_scaled_lots(spec, rules, 17.0, 26.0), 0.65)
        self.assertEqual(risk_scaled_lots(spec, rules, 17.0, 23.0), 0.73)   # 0.7391
        # A coarser step: base 0.30 (0.28 snaps to 0.3) x 17/21 = 0.243 -> 0.20.
        coarse = {"minVolume": 0.10, "volumeStep": 0.10}
        self.assertEqual(risk_scaled_lots(coarse, {"lot_multiplier": 2.8}, 17.0, 21.0), 0.2)

    def test_rand_risk_never_exceeds_the_unscaled_risk(self):
        spec = {"minVolume": 0.01, "volumeStep": 0.01}
        rules = {"lot_multiplier": 30}
        base = pilot.sized_lots(spec, rules)
        for sl_pts in (18.0, 19.0, 23.0, 29.0, 34.0, 41.0, 77.0):
            lots = risk_scaled_lots(spec, rules, 17.0, sl_pts)
            self.assertLessEqual(lots * sl_pts, base * 17.0 + 1e-9, sl_pts)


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

    def __init__(self, spec=None):
        self.order = None
        self.spec = spec or {"minVolume": 0.10, "volumeStep": 0.01, "digits": 2,
                             "contractSize": 1}

    async def positions(self):
        return []

    async def symbol_spec(self, symbol):
        return self.spec

    async def price(self, symbol):
        return {"ask": 6890.0, "bid": 6890.0}

    async def account_information(self):
        return {"equity": 8453.0}

    async def market_order(self, symbol, side, lots, sl, tp):
        self.order = (symbol, side, lots, sl, tp)
        return {"positionId": "p1"}

    async def get_position(self, position_id):
        return {"openPrice": 6890.0}


class ConsiderAdaptiveStopTests(unittest.IsolatedAsyncioTestCase):
    """Base size 0.20 lots (min 0.10 x 2). At 17 pts the stop is the configured
    one; at 24.5 pts of range it widens to 34 and the size halves to 0.10.
    One rand per point per lot x 10 -> 0.10 lots is R1.00 per point."""
    PRICE = 6890.0

    async def _trade(self, score=-1.0, noise=24.5, horizon=30, factors=None,
                     max_daily_loss=None, noise_error=None, factors_error=None,
                     **rule_overrides):
        rules = {"pilot_enabled": True, "pilot_min_score": 0.5, "instruments": ["US500m"],
                 "point_exits": POINT_EXITS, "guard_mode": "learn",
                 "critic_min_stop_atr": MIN_ATR, "lot_multiplier": 2,
                 **rule_overrides}
        if max_daily_loss is not None:
            rules["max_daily_loss"] = max_daily_loss
        signal = {"id": 1, "symbol": "US500m", "score": score, "summary": "s",
                  "indicators": {}}
        broker, db = FakeBroker(), FakeSupabase()
        reviewed = {}

        def fake_review(supabase, rules, **kw):
            reviewed.update(kw)
            return []

        noise_patch = (mock.patch.object(pilot.critic, "noise_scale", side_effect=noise_error)
                       if noise_error else
                       mock.patch.object(pilot.critic, "noise_scale", return_value=noise))
        factors_patch = (mock.patch.object(pilot.money, "load_factors", side_effect=factors_error)
                         if factors_error else
                         mock.patch.object(pilot.money, "load_factors",
                                           return_value={"US500m": 10.0} if factors is None
                                           else factors))
        with mock.patch.object(pilot.critic, "review_trade", side_effect=fake_review), \
                mock.patch.object(pilot.critic, "horizon_minutes", return_value=horizon), \
                noise_patch, factors_patch:
            opened = await pilot.consider(broker, db, rules, signal)
        return opened, broker, db, reviewed

    @staticmethod
    def _skips(db):
        return [row["detail"] for table, row in db.rows
                if table == "decisions" and row["action"] == "skip"]

    @staticmethod
    def _reasons(db):
        return [row["reason"] for table, row in db.rows if table == "trades"]

    async def test_a_widened_trade_has_the_wide_stop_and_half_the_size(self):
        opened, broker, db, reviewed = await self._trade(score=-1.0)
        self.assertTrue(opened)
        symbol, side, lots, sl, tp = broker.order
        self.assertEqual(side, "short")
        self.assertEqual(lots, 0.10)                       # 0.20 x 17/34
        self.assertEqual(sl, self.PRICE + 34.0)
        self.assertEqual(tp, self.PRICE - 34.0 * 5.0)      # full conviction -> 5x the new stop
        # The critic is shown the widened exits, not the configured ones.
        self.assertEqual(reviewed["stop_loss"], sl)
        self.assertEqual(reviewed["lots"], 0.10)

    async def test_the_reason_says_the_stop_was_widened_and_never_mentions_lots(self):
        _, _, db, _ = await self._trade(score=-1.0)
        reasons = self._reasons(db)
        self.assertEqual(len(reasons), 1)
        self.assertIn("; stop widened to 34 pts for a 24.5 pt 30m range; "
                      "size scaled to hold risk", reasons[0])
        decisions = [row["detail"] for table, row in db.rows
                     if table == "decisions" and row["action"].startswith("open")]
        # "PILOT" is not the word; the size must never be spoken of in lots.
        self.assertTrue(all(not re.search(r"\blots?\b", d, re.I)
                            for d in decisions + reasons))

    async def test_a_calm_market_trades_exactly_as_before(self):
        opened, broker, db, _ = await self._trade(score=-1.0, noise=10.0)
        self.assertTrue(opened)
        _, _, lots, sl, tp = broker.order
        self.assertEqual(lots, 0.20)
        self.assertEqual(sl, self.PRICE + 17.0)
        self.assertEqual(tp, self.PRICE - 85.0)
        self.assertNotIn("widened", self._reasons(db)[0])

    async def test_an_unknown_range_keeps_the_configured_stop(self):
        opened, broker, db, _ = await self._trade(score=-1.0, noise=None)
        self.assertTrue(opened)
        self.assertEqual(broker.order[2], 0.20)
        self.assertEqual(broker.order[3], self.PRICE + 17.0)
        self.assertNotIn("widened", self._reasons(db)[0])

    async def test_a_failing_range_lookup_is_survived(self):
        opened, broker, db, _ = await self._trade(
            score=-1.0, noise_error=RuntimeError("db down"))
        self.assertTrue(opened)
        self.assertEqual(broker.order[2], 0.20)
        self.assertEqual(broker.order[3], self.PRICE + 17.0)

    async def test_a_scout_trade_is_still_minimum_size_after_widening(self):
        opened, broker, _, _ = await self._trade(score=0.35)
        self.assertTrue(opened)
        _, side, lots, sl, _ = broker.order
        self.assertEqual(side, "long")
        self.assertEqual(lots, 0.10)                       # the broker minimum, as today
        self.assertEqual(sl, self.PRICE - 34.0)

    # One lot is worth R10 per point here, so 0.10 lots is R1.00 per point and a
    # 34 pt stop risks exactly R34.
    async def test_over_the_daily_cap_even_at_the_smallest_size_is_a_skip(self):
        opened, broker, db, _ = await self._trade(score=-1.0, max_daily_loss=33)
        self.assertFalse(opened)
        self.assertIsNone(broker.order)
        self.assertEqual(self._skips(db), [
            "SIZE refused short US500m: a full 34 pt stop would cost R34 at "
            "the size left after scaling, over the R33 daily cap"])
        self.assertEqual(self._reasons(db), [])

    async def test_exactly_at_the_daily_cap_still_trades(self):
        opened, broker, _, _ = await self._trade(score=-1.0, max_daily_loss=34)
        self.assertTrue(opened)
        self.assertIsNotNone(broker.order)

    async def test_below_the_daily_cap_trades(self):
        opened, _, db, _ = await self._trade(score=-1.0, max_daily_loss=120)
        self.assertTrue(opened)
        self.assertEqual(self._skips(db), [])

    async def test_the_cap_check_is_for_widened_stops_only(self):
        opened, _, _, _ = await self._trade(score=-1.0, noise=10.0, max_daily_loss=1)
        self.assertTrue(opened)

    async def test_an_unknown_rand_value_does_not_block(self):
        opened, _, _, _ = await self._trade(score=-1.0, max_daily_loss=1, factors={})
        self.assertTrue(opened)
        opened, _, _, _ = await self._trade(
            score=-1.0, max_daily_loss=1, factors_error=RuntimeError("db down"))
        self.assertTrue(opened)

    async def test_no_cap_set_does_not_block(self):
        opened, _, _, _ = await self._trade(score=-1.0)
        self.assertTrue(opened)


if __name__ == "__main__":
    unittest.main()
