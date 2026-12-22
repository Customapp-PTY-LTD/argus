"""The band-fade signal source: resample_ohlc and TrendAnalyzer.maybe_emit_bands.

What is pinned here is the wiring, not the rule: bands.detect is patched (the
rule has its own tests in test_bands.py) and so is vix.regime. The runner's
`bands_enabled` gate and the 15-minute VIX refresh are not tested: Runner has
no seam short of constructing the whole loop with a broker, a watchdog and a
credential desk, and the two blocks are a literal `if rules.get(...)` and a
`_due` guard around a try/except.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: the database is a fake.
"""

import datetime
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import analysis, bands, vix  # noqa: E402

UTC = datetime.timezone.utc
# Fixed "now", 7.5 minutes into the 15:00 bar: that bar is still forming.
NOW = datetime.datetime(2026, 11, 6, 15, 7, 30, tzinfo=UTC)
LAST_COMPLETE_BAR = datetime.datetime(2026, 11, 6, 14, 45, tzinfo=UTC)
SYMBOL = "US500m"
CALM = {"symbol": "^VIX", "last": 15.0, "last_at": "2026-11-06T15:00:00+00:00",
        "median": 17.0, "calm": True, "n": 1560}
ELEVATED = dict(CALM, last=24.0, calm=False)


def ts(minute: int, hour: int = 10) -> str:
    return datetime.datetime(2026, 11, 6, hour, minute, tzinfo=UTC).isoformat()


def candle(time, o, h, l, c) -> dict:
    return {"time": time, "open": o, "high": h, "low": l, "close": c}


def one_minute_rows(complete_bars: int) -> list:
    """1m rows from `complete_bars` 15m bars before the forming 15:00 bar,
    through 15:07. Newest first is applied by the fake, not here."""
    start = datetime.datetime(2026, 11, 6, 15, 0, tzinfo=UTC) \
        - datetime.timedelta(minutes=15 * complete_bars)
    rows = []
    for i in range(15 * complete_bars + 8):
        t = start + datetime.timedelta(minutes=i)
        px = 7400.0 + (i % 11) * 0.1
        rows.append(candle(t.isoformat(), px, px + 0.2, px - 0.2, px + 0.05))
    return rows


def make_setup(side: int = 1) -> "bands.Setup":
    return bands.Setup(
        side=side, index=99, time=LAST_COMPLETE_BAR, close=7379.0,
        mid=7391.2, up=7402.0 if side > 0 else 7381.0,
        lo=7381.0 if side > 0 else 7380.4, pct_b=-0.12 if side > 0 else 1.12,
        bw=0.30, bw_median=0.45, level=1, extreme=False)


class FakeSupabase:
    """Serves brain_settings and 1m market_candles; keeps `signals` rows so a
    cooldown query sees what was inserted."""

    def __init__(self, bars=75, timeframe="15m", brain=None, signals=None):
        self.candles = one_minute_rows(bars)
        self.brain = dict({"analysis_timeframe": timeframe}, **(brain or {}))
        self.signals = list(signals or [])
        self.inserted = []

    def select_one(self, table, filters=None, columns="*"):
        return dict(self.brain) if table == "brain_settings" else None

    def select_all(self, table, filters=None, columns="*", order=None, limit=None):
        assert table == "market_candles" and filters["timeframe"] == "1m"
        rows = sorted(self.candles, key=lambda r: r["time"],
                      reverse=(order == "time.desc"))
        return rows[:limit]

    def select(self, table, filters=None, columns="*", order=None, limit=None,
               offset=None):
        assert table == "signals"
        out = [r for r in self.signals if self._match(r, filters or {})]
        return out[:limit]

    @staticmethod
    def _match(row, filters) -> bool:
        for col, cond in filters.items():
            if col == "instruments":
                if cond[len("cs.{"):-1] not in row.get("instruments", []):
                    return False
            elif isinstance(cond, str) and cond.startswith("gte."):
                if datetime.datetime.fromisoformat(row[col]) < \
                        datetime.datetime.fromisoformat(cond[4:]):
                    return False
            elif row.get(col) != cond:
                return False
        return True

    def insert(self, table, values, on_conflict=None, merge=False):
        assert table == "signals"
        row = dict(values, id=len(self.signals) + 1, at=NOW.isoformat())
        self.signals.append(row)
        self.inserted.append(values)
        return [row]


def analyzer(db) -> "analysis.TrendAnalyzer":
    return analysis.TrendAnalyzer(db)


def emit(db, setup, regime, level=None):
    """One maybe_emit_bands call with the clock, detect and regime pinned."""
    with mock.patch.object(analysis, "_utc_now", return_value=NOW), \
            mock.patch.object(bands, "detect", return_value=setup) as detect, \
            mock.patch.object(vix, "regime", return_value=regime):
        return analyzer(db).maybe_emit_bands(SYMBOL, level), detect


class ResampleTests(unittest.TestCase):
    ROWS = [
        candle(ts(0), 1.0, 2.0, 0.5, 1.5),
        candle(ts(1), 1.5, 3.0, 1.0, 2.0),
        candle(ts(4), 2.0, 2.5, 1.8, 2.2),
        candle(ts(5), 2.2, 2.4, 2.0, 2.1),
        candle(ts(7), 2.1, 2.3, 1.9, 2.0),
    ]

    def test_buckets_take_first_open_max_high_min_low_last_close(self):
        bars = analysis.resample_ohlc(self.ROWS, 5)
        self.assertEqual(len(bars), 2)
        first, second = bars
        self.assertEqual((first["open"], first["high"], first["low"], first["close"]),
                         (1.0, 3.0, 0.5, 2.2))
        self.assertEqual((second["open"], second["high"], second["low"], second["close"]),
                         (2.2, 2.4, 1.9, 2.0))
        self.assertEqual(first["time"], datetime.datetime(2026, 11, 6, 10, 0, tzinfo=UTC))
        self.assertEqual(second["time"], datetime.datetime(2026, 11, 6, 10, 5, tzinfo=UTC))
        self.assertIsNotNone(first["time"].tzinfo)

    def test_wall_clock_boundaries_split_a_15m_bar_at_the_quarter_hour(self):
        rows = [candle(ts(14), 1, 1, 1, 1), candle(ts(15), 2, 2, 2, 2)]
        bars = analysis.resample_ohlc(rows, 15)
        self.assertEqual([b["time"].minute for b in bars], [0, 15])

    def test_accepts_datetimes_and_z_suffixed_strings(self):
        rows = [candle(datetime.datetime(2026, 11, 6, 10, 0), 1, 2, 0, 1),
                candle("2026-11-06T10:01:00Z", 1, 3, 1, 2)]
        bars = analysis.resample_ohlc(rows, 5)
        self.assertEqual(len(bars), 1)
        self.assertEqual((bars[0]["high"], bars[0]["close"]), (3.0, 2.0))

    def test_the_forming_bar_is_dropped_only_when_now_is_given(self):
        now = datetime.datetime(2026, 11, 6, 10, 8, tzinfo=UTC)   # 10:05 bar ends 10:10
        self.assertEqual(len(analysis.resample_ohlc(self.ROWS, 5)), 2)
        kept = analysis.resample_ohlc(self.ROWS, 5, now=now)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["time"].minute, 0)

    def test_a_bar_whose_end_has_passed_is_not_forming(self):
        now = datetime.datetime(2026, 11, 6, 10, 10, tzinfo=UTC)
        self.assertEqual(len(analysis.resample_ohlc(self.ROWS, 5, now=now)), 2)

    def test_empty_input_gives_no_bars(self):
        self.assertEqual(analysis.resample_ohlc([], 15, now=NOW), [])


class MaybeEmitBandsTests(unittest.TestCase):
    def test_under_sixty_bars_it_stays_quiet_and_never_asks_detect(self):
        db = FakeSupabase(bars=59)
        result, detect = emit(db, make_setup(), CALM)
        self.assertIsNone(result)
        detect.assert_not_called()
        self.assertEqual(db.inserted, [])

    def test_sixty_bars_is_enough_to_ask_detect(self):
        db = FakeSupabase(bars=60)
        result, detect = emit(db, None, CALM)
        self.assertIsNone(result)
        detect.assert_called_once()

    def test_no_setup_no_signal(self):
        db = FakeSupabase()
        result, detect = emit(db, None, CALM)
        self.assertIsNone(result)
        self.assertEqual(db.inserted, [])
        bars, level = detect.call_args.args
        self.assertEqual(level, 1)
        # Completed bars only: the forming 15:00 bar is not handed over.
        self.assertEqual(bars[-1]["time"], LAST_COMPLETE_BAR)
        self.assertIsNotNone(bars[-1]["time"].tzinfo)

    def test_a_long_setup_writes_a_bands_technical_signal(self):
        db = FakeSupabase()
        setup = make_setup(1)
        result, _ = emit(db, setup, CALM)
        self.assertEqual(len(db.inserted), 1)
        row = db.inserted[0]
        self.assertEqual(row["source"], "bands")
        self.assertEqual(row["kind"], "technical")
        self.assertEqual(row["instruments"], [SYMBOL])
        self.assertEqual(row["horizon_minutes"], 30)
        self.assertGreater(row["score"], 0)
        self.assertEqual(row["score"], bands.score(setup, True))
        self.assertEqual(row["raw"]["regime"]["calm"], True)
        self.assertEqual(row["raw"]["regime"]["symbol"], "^VIX")
        self.assertEqual(row["raw"]["level"], 1)
        self.assertEqual(row["raw"]["side"], 1)
        self.assertEqual(row["raw"]["time"], LAST_COMPLETE_BAR.isoformat())
        json.dumps(row["raw"])   # plain values only
        headline = row["headline"]
        self.assertTrue(headline.isascii())
        for part in (SYMBOL, "15m band fade", "below", "(%B -0.12)", "fading long",
                     "7391.2", "VIX calm"):
            self.assertIn(part, headline)
        self.assertEqual(result["id"], 1)
        self.assertEqual(result["symbol"], SYMBOL)
        self.assertEqual(result["score"], row["score"])
        self.assertEqual(result["summary"], headline)
        self.assertEqual(result["indicators"], row["raw"])

    def test_a_short_setup_scores_negative_and_reads_above_and_short(self):
        db = FakeSupabase()
        result, _ = emit(db, make_setup(-1), CALM)
        row = db.inserted[0]
        self.assertLess(row["score"], 0)
        self.assertIn("above", row["headline"])
        self.assertIn("fading short", row["headline"])
        self.assertLess(result["score"], 0)

    def test_it_writes_a_signal_row_and_nothing_else(self):
        # FakeSupabase.insert asserts table == "signals", so a brain_state
        # write (which the other emitter makes) would fail here.
        db = FakeSupabase()
        emit(db, make_setup(), CALM)
        self.assertEqual(len(db.inserted), 1)

    def test_the_cooldown_blocks_a_second_emit_in_the_window(self):
        db = FakeSupabase()
        first, _ = emit(db, make_setup(), CALM)
        second, _ = emit(db, make_setup(), CALM)
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(len(db.inserted), 1)

    def test_a_technical_source_row_in_the_window_does_not_block(self):
        db = FakeSupabase(signals=[
            {"source": "technical", "kind": "technical", "instruments": [SYMBOL],
             "at": NOW.isoformat()},
            {"source": "pullback", "kind": "technical", "instruments": [SYMBOL],
             "at": NOW.isoformat()},
        ])
        result, _ = emit(db, make_setup(), CALM)
        self.assertIsNotNone(result)
        self.assertEqual(len(db.inserted), 1)

    def test_an_old_bands_row_or_another_instruments_does_not_block(self):
        old = (NOW - datetime.timedelta(minutes=20)).isoformat()
        db = FakeSupabase(signals=[
            {"source": "bands", "kind": "technical", "instruments": [SYMBOL], "at": old},
            {"source": "bands", "kind": "technical", "instruments": ["USTECm"],
             "at": NOW.isoformat()},
        ])
        result, _ = emit(db, make_setup(), CALM)
        self.assertIsNotNone(result)

    def test_the_window_is_at_least_one_bar_on_a_1h_timeframe(self):
        # 40 minutes ago is outside the 15-minute cooldown but inside one 1h bar,
        # whose setup is still the last completed bar - so it must still block.
        recent = (NOW - datetime.timedelta(minutes=40)).isoformat()
        db = FakeSupabase(timeframe="1h", signals=[
            {"source": "bands", "kind": "technical", "instruments": [SYMBOL],
             "at": recent}])
        db.candles = one_minute_rows(300)   # 75 hours of 1m rows = 75 hourly bars
        result, _ = emit(db, make_setup(), CALM)
        self.assertIsNone(result)

    def test_the_vix_gate_stands_aside_at_level_1_when_not_calm(self):
        self.assertTrue(bands.LEVELS[1].vix_gate)
        db = FakeSupabase()
        result, detect = emit(db, make_setup(), ELEVATED)
        self.assertIsNone(result)
        self.assertEqual(db.inserted, [])
        self.assertEqual(detect.call_args.args[1], 1)

    def test_level_2_has_no_vix_gate_and_records_the_elevated_regime(self):
        self.assertFalse(bands.LEVELS[2].vix_gate)
        db = FakeSupabase()
        result, detect = emit(db, make_setup(), ELEVATED, level=2)
        self.assertIsNotNone(result)
        self.assertEqual(detect.call_args.args[1], 2)
        row = db.inserted[0]
        self.assertEqual(row["raw"]["level"], 2)
        self.assertEqual(row["raw"]["regime"]["calm"], False)
        self.assertIn("VIX elevated", row["headline"])

    def test_the_level_defaults_to_brain_settings_bands_level(self):
        db = FakeSupabase(brain={"bands_level": 2})
        result, detect = emit(db, make_setup(), ELEVATED)
        self.assertIsNotNone(result)
        self.assertEqual(detect.call_args.args[1], 2)

    def test_an_unknown_regime_does_not_gate_and_says_so(self):
        db = FakeSupabase()
        result, _ = emit(db, make_setup(), None)
        self.assertIsNotNone(result)
        row = db.inserted[0]
        self.assertIsNone(row["raw"]["regime"])
        self.assertIn("VIX unknown", row["headline"])
        self.assertEqual(row["score"], bands.score(make_setup(), None))

    def test_a_failing_regime_lookup_reads_as_unknown(self):
        db = FakeSupabase()
        with mock.patch.object(analysis, "_utc_now", return_value=NOW), \
                mock.patch.object(bands, "detect", return_value=make_setup()), \
                mock.patch.object(vix, "regime", side_effect=RuntimeError("down")):
            result = analyzer(db).maybe_emit_bands(SYMBOL)
        self.assertIsNotNone(result)
        self.assertIn("VIX unknown", db.inserted[0]["headline"])

    def test_an_unknown_level_stands_aside_instead_of_guessing(self):
        db = FakeSupabase(brain={"bands_level": 9})
        result, detect = emit(db, make_setup(), CALM)
        self.assertIsNone(result)
        detect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
