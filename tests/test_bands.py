"""Index bands rule (src/argus/bands.py): indicators, flat test, detection,
score, backtest and the random baseline.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network, no database: every bar is synthetic.

The detection scenarios share one construction (breach_closes): a long
stretch of alternating closes at a chosen amplitude (it sets the trailing
median band width), then 40 calm bars, then one outlier close that breaks the
band. A 20-close window of alternating closes has mean 100 and a population
sd equal to the amplitude, so the numbers are exact and easy to reason about.
"""

import math
import pathlib
import sys
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import bands  # noqa: E402
from argus.bands import LEVELS, Setup  # noqa: E402
from argus.critic import RR_MIN  # noqa: E402

UTC = timezone.utc
NY = ZoneInfo("America/New_York")
SIG = 240       # index of the signal bar in every breach_closes() series


def ny(h, m, day=3):
    """UTC instant for a New York wall time in Feb 2026 (EST, no DST edge)."""
    return datetime(2026, 2, day, h, m, tzinfo=NY).astimezone(UTC)


def make_bars(specs, anchor_index, anchor_time, step=15):
    """Bars on a step-minute grid with specs[anchor_index] at anchor_time.
    A spec is a float close (open = previous close, 0.02 wicks) or a full
    (open, high, low, close) tuple."""
    out, prev = [], None
    for j, s in enumerate(specs):
        t = anchor_time + timedelta(minutes=step * (j - anchor_index))
        if isinstance(s, tuple):
            o, h, l, c = s
        else:
            c = s
            o = c if prev is None else prev
            h, l = max(o, c) + 0.02, min(o, c) - 0.02
        out.append({"time": t, "open": o, "high": h, "low": l, "close": c})
        prev = c
    return out


def bar(t, o, h, l, c):
    return {"time": t, "open": o, "high": h, "low": l, "close": c}


def breach_closes(side=1, ratio=0.9, d=1.0):
    """Closes whose last bar (index SIG) is the first close outside the band
    and whose band width is `ratio` x the trailing median width."""
    calm = [100 + 0.25 * (-1) ** j for j in range(200, 240)]
    sig = 100 - side * d
    bw = bands.band_width(*bands.bollinger(calm + [sig])[-1])
    amp = bw / (4 * ratio)
    wide = [100 + amp * (-1) ** j for j in range(200)]
    return wide + calm + [sig]


def sig_bars(side=1, ratio=0.9, d=1.0, at=None):
    return make_bars(breach_closes(side, ratio, d), SIG, at or ny(11, 0))


def quiet(entry, k):
    """k bars that sit on the entry price and touch no stop or target."""
    return [(entry, entry + 0.02, entry - 0.02, entry)] * k


def geometry(closes):
    """(mid, half) of the signal bar."""
    mid, _, lo = bands.bollinger(closes)[SIG]
    return mid, mid - lo


def scenario(post, **kw):
    """Signal bar at SIG (long by default) followed by explicit post bars."""
    base = breach_closes(**{k: v for k, v in kw.items() if k != "at"})
    return make_bars(base + post, SIG, kw.get("at") or ny(11, 0)), base


class IndicatorTests(unittest.TestCase):
    def test_bollinger_matches_hand_computed_values(self):
        closes = [float(x) for x in range(1, 21)]            # 1..20
        # mean 10.5; population variance = (20^2 - 1) / 12 = 399 / 12 = 33.25
        mid = 10.5
        sd = math.sqrt(399 / 12)
        out = bands.bollinger(closes)
        self.assertEqual(out[:19], [None] * 19)
        self.assertAlmostEqual(out[19][0], mid)
        self.assertAlmostEqual(out[19][1], mid + 2 * sd)
        self.assertAlmostEqual(out[19][2], mid - 2 * sd)
        self.assertAlmostEqual(sd, 5.7662812973, places=9)

    def test_bollinger_divides_by_n_not_n_minus_one(self):
        closes = [float(x) for x in range(1, 21)]
        sample_sd = math.sqrt(399 / 12 * 20 / 19)
        up = bands.bollinger(closes)[19][1]
        self.assertNotAlmostEqual(up, 10.5 + 2 * sample_sd, places=3)

    def test_bollinger_window_slides(self):
        closes = [float(x) for x in range(1, 22)]            # 1..21
        out = bands.bollinger(closes)
        # window is now 2..21: same spread, mean 11.5
        self.assertAlmostEqual(out[20][0], 11.5)
        self.assertAlmostEqual(out[20][1], 11.5 + 2 * math.sqrt(399 / 12))

    def test_bollinger_constant_window_has_no_width(self):
        self.assertEqual(bands.bollinger([5.0] * 20)[19], (5.0, 5.0, 5.0))

    def test_bollinger_custom_n_and_k(self):
        out = bands.bollinger([1.0, 3.0], n=2, k=1.0)
        self.assertIsNone(out[0])
        self.assertEqual(out[1], (2.0, 3.0, 1.0))             # sd = 1

    def test_bollinger_too_short_is_all_none(self):
        self.assertEqual(bands.bollinger([1.0] * 5), [None] * 5)
        self.assertEqual(bands.bollinger([]), [])

    def test_pct_b(self):
        self.assertEqual(bands.pct_b(98.0, 102.0, 98.0), 0.0)
        self.assertEqual(bands.pct_b(102.0, 102.0, 98.0), 1.0)
        self.assertEqual(bands.pct_b(100.0, 102.0, 98.0), 0.5)
        self.assertEqual(bands.pct_b(97.0, 102.0, 98.0), -0.25)
        self.assertEqual(bands.pct_b(103.0, 102.0, 98.0), 1.25)

    def test_pct_b_with_no_width_is_half(self):
        self.assertEqual(bands.pct_b(100.0, 100.0, 100.0), 0.5)
        self.assertEqual(bands.pct_b(105.0, 100.0, 100.0), 0.5)

    def test_band_width(self):
        self.assertEqual(bands.band_width(100.0, 102.0, 98.0), 4.0)
        self.assertEqual(bands.band_width(50.0, 51.0, 49.0), 4.0)
        self.assertEqual(bands.band_width(100.0, 100.0, 100.0), 0.0)

    def test_band_width_zero_mid_does_not_divide(self):
        self.assertEqual(bands.band_width(0.0, 1.0, -1.0), 0.0)

    def test_ny_minutes_follows_daylight_saving(self):
        winter = datetime(2026, 2, 3, 15, 0, tzinfo=UTC)      # EST, UTC-5
        summer = datetime(2026, 7, 7, 14, 0, tzinfo=UTC)      # EDT, UTC-4
        self.assertEqual(bands.ny_minutes(winter), 600)
        self.assertEqual(bands.ny_minutes(summer), 600)

    def test_ny_date_is_the_new_york_date(self):
        late = datetime(2026, 2, 4, 3, 0, tzinfo=UTC)         # 22:00 on the 3rd in NY
        self.assertEqual(bands.ny_date(late).isoformat(), "2026-02-03")
        self.assertEqual(bands.ny_minutes(late), 22 * 60)


class LevelTableTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((bands.N, bands.K), (20, 2.0))
        self.assertEqual(bands.TRAILING_BARS, 520)
        self.assertEqual(bands.MIN_TRAILING, 60)
        self.assertEqual(bands.DRIFT_BARS, 10)
        self.assertEqual(bands.HOLD_HOURS, 2)

    def test_levels_table(self):
        self.assertEqual(sorted(LEVELS), [1, 2, 3, 4, 5])
        self.assertEqual(LEVELS[1], ("Conservative", 1.0, 0.25, (600, 945), True, False))
        self.assertEqual(LEVELS[2], ("Careful", 1.0, 0.25, (600, 945), False, False))
        self.assertEqual(LEVELS[3], ("Moderate", 1.25, 0.35, (600, 945), False, False))
        self.assertEqual(LEVELS[4], ("Assertive", 1.5, 0.5, (585, 950), False, True))
        self.assertEqual(LEVELS[5], ("Aggressive", math.inf, math.inf, (585, 950), False, True))

    def test_level_fields_are_named(self):
        self.assertEqual(LEVELS[3].bw_mult, 1.25)
        self.assertEqual(LEVELS[1].vix_gate, True)
        self.assertEqual(LEVELS[2].vix_gate, False)
        self.assertEqual(LEVELS[4].extremes, True)
        self.assertEqual(LEVELS[3].window, (600, 945))


def flat_bands(n_prior, last, prior=(100.0, 101.0, 99.0)):
    """19 leading Nones, n_prior identical bands, then the band under test."""
    return [None] * 19 + [prior] * n_prior + [last]


class IsFlatTests(unittest.TestCase):
    NARROW = (100.0, 100.5, 99.5)             # width 1.0 vs the prior 2.0

    def test_needs_min_trailing_prior_widths(self):
        short = flat_bands(bands.MIN_TRAILING - 1, self.NARROW)
        enough = flat_bands(bands.MIN_TRAILING, self.NARROW)
        self.assertFalse(bands.is_flat(short, len(short) - 1, LEVELS[1]))
        self.assertTrue(bands.is_flat(enough, len(enough) - 1, LEVELS[1]))

    def test_level_five_still_needs_the_history(self):
        short = flat_bands(bands.MIN_TRAILING - 1, (100.0, 150.0, 50.0))
        enough = flat_bands(bands.MIN_TRAILING, (100.0, 150.0, 50.0))
        self.assertFalse(bands.is_flat(short, len(short) - 1, LEVELS[5]))
        self.assertTrue(bands.is_flat(enough, len(enough) - 1, LEVELS[5]))

    def test_level_five_survives_zero_width_bands(self):
        flat = (100.0, 100.0, 100.0)
        b = flat_bands(60, flat, prior=flat)
        self.assertTrue(bands.is_flat(b, len(b) - 1, LEVELS[5]))

    def test_wider_than_the_median_is_not_flat(self):
        wide = (100.0, 101.2, 98.8)           # width 2.4 vs median 2.0
        b = flat_bands(60, wide)
        i = len(b) - 1
        self.assertFalse(bands.is_flat(b, i, LEVELS[1]))      # 1.0 x
        self.assertTrue(bands.is_flat(b, i, LEVELS[3]))       # 1.25 x = 2.5
        wider = (100.0, 101.6, 98.4)          # width 3.2
        b = flat_bands(60, wider)
        self.assertFalse(bands.is_flat(b, len(b) - 1, LEVELS[3]))
        self.assertFalse(bands.is_flat(b, len(b) - 1, LEVELS[4]))   # 1.5 x = 3.0
        self.assertTrue(bands.is_flat(b, len(b) - 1, LEVELS[5]))

    def test_trailing_median_excludes_the_bar_itself(self):
        # prior: 30 bars of width 1.0 and 30 of width 3.0 -> median 2.0.
        # The bar under test is 2.5 wide. Excluding it: 2.5 > 2.0, not flat.
        # Including it the median would be 2.5 and it would (wrongly) pass.
        b = ([None] * 19 + [(100.0, 100.5, 99.5)] * 30
             + [(100.0, 101.5, 98.5)] * 30 + [(100.0, 101.25, 98.75)])
        self.assertFalse(bands.is_flat(b, len(b) - 1, LEVELS[2]))

    def test_median_only_looks_back_trailing_bars(self):
        # 600 old bars of width 10, then 520 of width 2, then width 5. Over
        # the trailing 520 the median is 2 (5 is too wide); over everything
        # it would be 10 (5 would pass).
        b = ([None] * 19 + [(100.0, 105.0, 95.0)] * 600
             + [(100.0, 101.0, 99.0)] * bands.TRAILING_BARS + [(100.0, 102.5, 97.5)])
        i = len(b) - 1
        self.assertFalse(bands.is_flat(b, i, LEVELS[1]))
        self.assertFalse(bands.is_flat(b, i, LEVELS[3]))

    def test_drift_both_ways(self):
        def last(shift):
            return (100.0 + shift, 101.0 + shift, 99.0 + shift)   # span 2.0
        for shift, level, expect in (
                (0.4, 1, True),       # 0.4 <= 0.25 x 2.0 = 0.5
                (0.6, 1, False),      # 0.6 >  0.5
                (0.6, 3, True),       # 0.6 <= 0.35 x 2.0 = 0.7
                (0.8, 3, False),      # 0.8 >  0.7
                (0.8, 4, True),       # 0.8 <= 0.5 x 2.0 = 1.0
                (1.2, 4, False),      # 1.2 >  1.0
                (1.2, 5, True)):      # infinite
            b = flat_bands(60, last(shift))
            self.assertEqual(bands.is_flat(b, len(b) - 1, LEVELS[level]), expect,
                             f"shift {shift} level {level}")

    def test_drift_downward_counts_the_same(self):
        # width grows a hair as the mid falls; levels 3 and up absorb that
        b = flat_bands(60, (99.4, 100.4, 98.4))                    # drift -0.6
        self.assertTrue(bands.is_flat(b, len(b) - 1, LEVELS[3]))   # 0.6 <= 0.7
        b = flat_bands(60, (99.2, 100.2, 98.2))                    # drift -0.8
        self.assertFalse(bands.is_flat(b, len(b) - 1, LEVELS[3]))  # 0.8 > 0.7

    def test_missing_band_is_not_flat(self):
        b = flat_bands(60, self.NARROW)
        self.assertFalse(bands.is_flat(b, 0, LEVELS[5]))
        self.assertFalse(bands.is_flat(b, len(b), LEVELS[5]))
        self.assertFalse(bands.is_flat(b, -1, LEVELS[5]))


class BreachTests(unittest.TestCase):
    BB = [(100.0, 102.0, 98.0), (100.0, 102.0, 98.0)]

    def _b(self, prev, now, extremes=False):
        return bands.breach([prev, now], self.BB, 1, extremes)

    def test_first_close_below_the_lower_band_is_a_fade_long(self):
        self.assertEqual(self._b(99.0, 97.9), 1)

    def test_first_close_above_the_upper_band_is_a_fade_short(self):
        self.assertEqual(self._b(101.0, 102.1), -1)

    def test_prior_close_on_the_band_still_counts_as_inside(self):
        self.assertEqual(self._b(98.0, 97.9), 1)
        self.assertEqual(self._b(102.0, 102.1), -1)

    def test_close_on_the_band_is_not_outside(self):
        self.assertEqual(self._b(99.0, 98.0), 0)
        self.assertEqual(self._b(101.0, 102.0), 0)

    def test_only_the_first_close_outside_counts(self):
        self.assertEqual(self._b(97.0, 96.0), 0)
        self.assertEqual(self._b(103.0, 104.0), 0)

    def test_missing_bands_give_no_signal(self):
        closes = [99.0, 97.0]
        self.assertEqual(bands.breach(closes, [None, self.BB[0]], 1, False), 0)
        self.assertEqual(bands.breach(closes, [self.BB[0], None], 1, False), 0)
        self.assertEqual(bands.breach(closes, self.BB, 0, False), 0)

    def test_extremes_are_ignored_unless_enabled(self):
        # inside the band, %B 0.25 -> 0.05
        self.assertEqual(self._b(99.0, 98.2), 0)
        self.assertEqual(self._b(99.0, 98.2, extremes=True), 1)
        # %B 0.75 -> 0.95
        self.assertEqual(self._b(101.0, 101.8), 0)
        self.assertEqual(self._b(101.0, 101.8, extremes=True), -1)

    def test_extremes_need_a_fresh_cross(self):
        self.assertEqual(self._b(98.2, 98.1, extremes=True), 0)    # already below 0.1
        self.assertEqual(self._b(101.8, 101.9, extremes=True), 0)  # already above 0.9

    def test_a_bar_that_is_both_is_counted_once(self):
        # outside the band AND a fresh %B cross: one signal, not two
        self.assertEqual(self._b(99.0, 97.9, extremes=True), 1)
        self.assertEqual(self._b(101.0, 102.1, extremes=True), -1)


class DetectTests(unittest.TestCase):
    def test_a_flat_breach_in_the_window_is_a_level_one_setup(self):
        bars = sig_bars(side=1, ratio=0.9)
        s = bands.detect(bars, level=1)
        self.assertIsInstance(s, Setup)
        self.assertEqual(s.side, 1)
        self.assertEqual(s.index, len(bars) - 1)
        self.assertEqual(s.time, bars[-1]["time"])
        self.assertEqual(s.close, bars[-1]["close"])
        self.assertEqual(s.level, 1)
        self.assertFalse(s.extreme)
        self.assertLess(s.close, s.lo)
        self.assertLess(s.pct_b, 0.0)
        self.assertGreater(s.up, s.mid)
        self.assertGreater(s.mid, s.lo)
        self.assertAlmostEqual(s.bw / s.bw_median, 0.9, places=3)
        self.assertAlmostEqual(s.bw, bands.band_width(s.mid, s.up, s.lo))

    def test_the_mirror_image_is_a_fade_short(self):
        s = bands.detect(sig_bars(side=-1, ratio=0.9), level=1)
        self.assertEqual(s.side, -1)
        self.assertGreater(s.close, s.up)
        self.assertGreater(s.pct_b, 1.0)
        self.assertEqual(s.level, 1)

    def test_no_breach_no_setup(self):
        closes = breach_closes()
        closes[-1] = 100.0                    # back at the middle band
        self.assertIsNone(bands.detect(make_bars(closes, SIG, ny(11, 0)), level=5))

    def test_only_the_last_bar_is_judged(self):
        closes = breach_closes() + [99.9]     # the breach is now one bar old
        bars = make_bars(closes, SIG, ny(11, 0))
        self.assertIsNone(bands.detect(bars, level=5))

    def test_too_little_history_gives_none(self):
        bars = sig_bars()
        self.assertIsNone(bands.detect(bars[-bands.START:], level=5))
        self.assertIsNone(bands.detect([], level=5))

    def test_unknown_level_is_rejected(self):
        with self.assertRaises(ValueError):
            bands.detect(sig_bars(), level=0)
        with self.assertRaises(ValueError):
            bands.detect(sig_bars(), level=6)

    def test_window_edges_for_levels_one_to_three(self):
        for hm, expect in (((9, 45), False), ((10, 0), True), ((15, 45), True),
                           ((16, 0), False)):
            bars = sig_bars(at=ny(*hm))
            for level in (1, 2, 3):
                got = bands.detect(bars, level=level)
                self.assertEqual(got is not None, expect, f"{hm} level {level}")

    def test_wide_window_for_levels_four_and_five(self):
        early = sig_bars(at=ny(9, 45))        # minute 585: inside 585..950 only
        for level in (1, 2, 3):
            self.assertIsNone(bands.detect(early, level=level))
        for level in (4, 5):
            s = bands.detect(early, level=level)
            self.assertIsNotNone(s)
            self.assertEqual(s.level, 4)      # lowest level whose window admits it
        for hm in ((9, 30), (16, 0)):
            self.assertIsNone(bands.detect(sig_bars(at=ny(*hm)), level=5))

    def test_setup_level_is_the_lowest_admitting_level(self):
        # band width as a multiple of the trailing median -> lowest level
        for ratio, lowest in ((0.9, 1), (1.1, 3), (1.4, 4), (2.0, 5)):
            bars = sig_bars(ratio=ratio)
            for level in range(1, 6):
                s = bands.detect(bars, level=level)
                if level < lowest:
                    self.assertIsNone(s, f"ratio {ratio} level {level}")
                else:
                    self.assertIsNotNone(s, f"ratio {ratio} level {level}")
                    self.assertEqual(s.level, lowest, f"ratio {ratio} level {level}")

    def test_extreme_only_signal_needs_level_four(self):
        bars = sig_bars(d=0.5)                # %B ~0.06: inside the band, below 0.1
        for level in (1, 2, 3):
            self.assertIsNone(bands.detect(bars, level=level))
        s = bands.detect(bars, level=4)
        self.assertIsNotNone(s)
        self.assertTrue(s.extreme)
        self.assertEqual(s.side, 1)
        self.assertEqual(s.level, 4)
        self.assertGreater(s.pct_b, 0.0)
        self.assertLess(s.pct_b, 0.1)

    def test_a_real_breach_is_not_marked_extreme_at_level_four(self):
        s = bands.detect(sig_bars(), level=4)
        self.assertFalse(s.extreme)
        self.assertEqual(s.level, 1)

    def test_detect_does_not_apply_the_vix_gate(self):
        # level 1 has a VIX gate; detect must still return the setup
        self.assertTrue(LEVELS[1].vix_gate)
        self.assertIsNotNone(bands.detect(sig_bars(), level=1))


def mk_setup(side=1, pct_b=-0.05, bw=1.0, bw_median=1.0):
    return Setup(side=side, index=300, time=ny(11, 0), close=99.0, mid=100.0,
                 up=101.0, lo=99.5, pct_b=pct_b, bw=bw, bw_median=bw_median,
                 level=1, extreme=False)


class ScoreTests(unittest.TestCase):
    def test_base_magnitude(self):
        self.assertAlmostEqual(bands.score(mk_setup(1), None), 0.6)
        self.assertAlmostEqual(bands.score(mk_setup(-1), None), -0.6)

    def test_deep_breach_adds_a_tenth_either_side(self):
        self.assertAlmostEqual(bands.score(mk_setup(1, pct_b=-0.2), None), 0.7)
        self.assertAlmostEqual(bands.score(mk_setup(-1, pct_b=1.2), None), -0.7)

    def test_deep_breach_edges_are_strict(self):
        self.assertAlmostEqual(bands.score(mk_setup(1, pct_b=-0.1), None), 0.6)
        self.assertAlmostEqual(bands.score(mk_setup(-1, pct_b=1.1), None), -0.6)

    def test_narrow_band_adds_a_tenth(self):
        self.assertAlmostEqual(bands.score(mk_setup(bw=0.75), None), 0.7)   # edge counts
        self.assertAlmostEqual(bands.score(mk_setup(bw=0.5), None), 0.7)
        self.assertAlmostEqual(bands.score(mk_setup(bw=0.76), None), 0.6)

    def test_calm_vix_adds_a_tenth_only_when_true(self):
        self.assertAlmostEqual(bands.score(mk_setup(), True), 0.7)
        self.assertAlmostEqual(bands.score(mk_setup(), False), 0.6)
        self.assertAlmostEqual(bands.score(mk_setup(), None), 0.6)

    def test_all_three_reach_the_cap_and_no_further(self):
        s = mk_setup(1, pct_b=-0.5, bw=0.4)
        self.assertAlmostEqual(bands.score(s, True), 0.9)
        self.assertAlmostEqual(bands.score(mk_setup(-1, pct_b=1.5, bw=0.4), True), -0.9)

    def test_magnitude_is_always_between_the_floor_and_the_cap(self):
        for side in (1, -1):
            for pb in (-0.5, -0.05, 0.5, 1.05, 1.5):
                for bw in (0.3, 1.0):
                    for vix in (True, False, None):
                        v = bands.score(mk_setup(side, pb, bw), vix)
                        self.assertGreaterEqual(abs(v), 0.6 - 1e-9)
                        self.assertLessEqual(abs(v), 0.9 + 1e-9)
                        self.assertEqual(v > 0, side == 1)


class HoldTests(unittest.TestCase):
    def test_bar_size_is_the_median_gap_of_the_last_twenty_bars(self):
        b = make_bars([100.0] * 30, 29, ny(11, 0), step=5)
        self.assertEqual(bands._bar_minutes(b), 5)
        self.assertEqual(bands._hold_bars(b), 24)         # 2h of 5m bars

    def test_one_session_gap_does_not_change_the_bar_size(self):
        b = make_bars([100.0] * 30, 29, ny(11, 0), step=15)
        b[-1] = dict(b[-1], time=b[-1]["time"] + timedelta(hours=17))
        self.assertEqual(bands._bar_minutes(b), 15)
        self.assertEqual(bands._hold_bars(b), 8)


class StatsTests(unittest.TestCase):
    def _t(self, pts, how="time"):
        return {"time": ny(11, 0), "side": 1, "entry": 100.0,
                "exit": 100.0 + pts, "how": how, "pts": pts}

    def test_roll_up(self):
        r = bands._stats([self._t(1.0, "target"), self._t(-0.5, "stop"),
                          self._t(2.0, "target")], spread=0.5)
        self.assertEqual(r["n"], 3)
        self.assertEqual(r["wins"], 2)
        self.assertAlmostEqual(r["win_rate"], 2 / 3)
        self.assertAlmostEqual(r["avg_pts"], 2.5 / 3)
        self.assertAlmostEqual(r["net_pts"], r["avg_pts"] - 0.5)
        self.assertAlmostEqual(r["total_net"], 2.5 - 3 * 0.5)
        self.assertAlmostEqual(r["profit_factor"], 3.0 / 0.5)
        self.assertEqual(r["exits"], {"target": 2, "stop": 1, "time": 0, "eod": 0})

    def test_profit_factor_is_99_with_no_losses(self):
        r = bands._stats([self._t(1.0, "target"), self._t(0.2)], spread=0.5)
        self.assertEqual(r["profit_factor"], 99.0)
        self.assertEqual(r["win_rate"], 1.0)

    def test_a_zero_point_trade_is_not_a_win(self):
        r = bands._stats([self._t(0.0)], spread=0.0)
        self.assertEqual(r["wins"], 0)

    def test_open_trades_are_listed_but_not_counted(self):
        trades = [self._t(1.0, "target"), self._t(-9.0, "open")]
        r = bands._stats(trades, spread=0.5)
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["wins"], 1)
        self.assertEqual(r["total_net"], 0.5)
        self.assertEqual(sum(r["exits"].values()), 1)
        self.assertEqual(len(r["trades"]), 2)

    def test_no_trades_is_all_zeros(self):
        r = bands._stats([], spread=0.5)
        self.assertEqual((r["n"], r["wins"], r["win_rate"], r["avg_pts"]), (0, 0, 0.0, 0.0))
        self.assertEqual((r["profit_factor"], r["total_net"]), (0.0, 0.0))
        self.assertEqual(r["trades"], [])


class BacktestTests(unittest.TestCase):
    def test_target_exit_at_the_middle_band(self):
        base = breach_closes()
        entry = base[SIG]
        mid, half = geometry(base)
        bars, _ = scenario([(entry, mid + 0.01, entry - 0.02, entry)] + quiet(entry, 10))
        r = bands.backtest(bars, level=1, spread=0.5)
        self.assertEqual(r["n"], 1)
        t = r["trades"][0]
        self.assertEqual(t["how"], "target")
        self.assertEqual(t["side"], 1)
        self.assertEqual(t["entry"], entry)               # next bar's open
        self.assertEqual(t["time"], bars[SIG + 1]["time"])
        self.assertAlmostEqual(t["exit"], mid)
        self.assertAlmostEqual(t["pts"], mid - entry)
        self.assertEqual(r["exits"], {"target": 1, "stop": 0, "time": 0, "eod": 0})
        self.assertEqual(r["wins"], 1)
        self.assertEqual(r["win_rate"], 1.0)
        self.assertEqual(r["profit_factor"], 99.0)
        self.assertAlmostEqual(r["net_pts"], r["avg_pts"] - 0.5)
        self.assertAlmostEqual(r["total_net"], (mid - entry) - 0.5)

    def test_stop_is_half_a_band_width_from_the_entry(self):
        base = breach_closes()
        entry = base[SIG]
        mid, half = geometry(base)
        stop = entry - half
        bars, _ = scenario([(entry, entry + 0.02, stop - 0.01, entry)] + quiet(entry, 10))
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 1)
        t = r["trades"][0]
        self.assertEqual(t["how"], "stop")
        self.assertAlmostEqual(t["exit"], stop)
        self.assertAlmostEqual(t["pts"], -half)
        self.assertEqual(r["wins"], 0)
        self.assertEqual(r["win_rate"], 0.0)
        self.assertAlmostEqual(r["net_pts"], -half - 0.5)
        self.assertEqual(r["profit_factor"], 0.0)

    def test_a_bar_touching_both_stop_and_target_is_a_stop(self):
        base = breach_closes()
        entry = base[SIG]
        mid, half = geometry(base)
        both = (entry, mid + 0.05, entry - half - 0.05, entry)
        bars, _ = scenario([both] + quiet(entry, 10))
        r = bands.backtest(bars)
        self.assertEqual(r["trades"][0]["how"], "stop")

    def test_time_exit_at_the_close_of_the_last_hold_bar(self):
        base = breach_closes()
        entry = base[SIG]
        post = quiet(entry, 7) + [(entry, entry + 0.04, entry - 0.02, entry + 0.03)] \
            + quiet(entry, 4)
        bars, _ = scenario(post)
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 1)
        t = r["trades"][0]
        self.assertEqual(t["how"], "time")
        self.assertEqual(t["exit"], entry + 0.03)         # bar SIG+8 = 2h of 15m bars
        self.assertAlmostEqual(t["pts"], 0.03)
        self.assertEqual(r["exits"]["time"], 1)

    def test_session_roll_exits_at_the_prior_bars_close(self):
        base = breach_closes()
        entry = base[SIG]
        t0 = ny(15, 45)                                   # last bar of the level window
        bars = make_bars(base, SIG, t0)
        bars.append(bar(ny(16, 0), entry, entry + 0.02, entry - 0.02, entry + 0.01))
        nxt = ny(9, 30, day=4)
        for j in range(25):
            bars.append(bar(nxt + timedelta(minutes=15 * j),
                            entry, entry + 0.02, entry - 0.02, entry))
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 1)
        t = r["trades"][0]
        self.assertEqual(t["how"], "eod")
        self.assertEqual(t["exit"], entry + 0.01)         # close of the 16:00 bar
        self.assertAlmostEqual(t["pts"], 0.01)
        self.assertEqual(r["exits"]["eod"], 1)

    def test_no_entry_when_the_next_bar_is_another_new_york_date(self):
        base = breach_closes()
        entry = base[SIG]
        bars = make_bars(base, SIG, ny(15, 45))
        nxt = ny(9, 30, day=4)
        for j in range(30):
            bars.append(bar(nxt + timedelta(minutes=15 * j),
                            entry, entry + 0.02, entry - 0.02, entry))
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 0)
        self.assertEqual(r["trades"], [])

    def test_data_that_runs_out_is_open_and_left_out_of_the_numbers(self):
        base = breach_closes()
        entry = base[SIG]
        bars, _ = scenario(quiet(entry, 3))               # hold needs 8 bars
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 0)
        self.assertEqual(r["wins"], 0)
        self.assertEqual(sum(r["exits"].values()), 0)
        self.assertEqual(len(r["trades"]), 1)
        self.assertEqual(r["trades"][0]["how"], "open")
        self.assertEqual(r["trades"][0]["exit"], bars[-1]["close"])

    def test_one_trade_at_a_time(self):
        # a second fresh breach two bars after the first, while the first
        # trade is still open: detect sees it, the backtest must not enter.
        base = breach_closes(ratio=0.6)
        entry = base[SIG]
        mid, half = geometry(base)
        back = (entry, mid - 0.1, entry - 0.01, mid - 0.15)
        again = (mid - 0.15, mid - 0.14, entry - 0.01, entry)
        bars, _ = scenario([back, again] + quiet(entry, 12), ratio=0.6)
        second = bands.detect(bars[:SIG + 3], level=1)
        self.assertIsNotNone(second, "the scenario needs a live second signal")
        self.assertEqual(second.index, SIG + 2)
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["trades"][0]["time"], bars[SIG + 1]["time"])
        self.assertEqual(r["trades"][0]["how"], "time")

    def test_short_side_mirrors(self):
        base = breach_closes(side=-1)
        entry = base[SIG]
        mid, up, lo = bands.bollinger(base)[SIG]
        half = mid - lo
        target_bar = (entry, entry + 0.02, mid - 0.01, entry)
        bars, _ = scenario([target_bar] + quiet(entry, 10), side=-1)
        r = bands.backtest(bars)
        self.assertEqual(r["n"], 1)
        t = r["trades"][0]
        self.assertEqual((t["side"], t["how"]), (-1, "target"))
        self.assertAlmostEqual(t["pts"], entry - mid)
        stop_bar = (entry, entry + half + 0.01, entry - 0.02, entry)
        bars, _ = scenario([stop_bar] + quiet(entry, 10), side=-1)
        t = bands.backtest(bars)["trades"][0]
        self.assertEqual(t["how"], "stop")
        self.assertAlmostEqual(t["pts"], -half)

    def test_argus_exits_target_is_rr_min_times_the_stop(self):
        base = breach_closes()
        entry = base[SIG]
        mid, half = geometry(base)
        far = entry + RR_MIN * half
        self.assertGreater(far, mid)
        # reaches the middle band only: the tool is out, argus stays in
        reach_mid = [(entry, mid + 0.01, entry - 0.02, entry)] + quiet(entry, 10)
        bars, _ = scenario(reach_mid)
        self.assertEqual(bands.backtest(bars, exits="tool")["trades"][0]["how"], "target")
        self.assertEqual(bands.backtest(bars, exits="argus")["trades"][0]["how"], "time")
        # reaches RR_MIN x the stop: argus books exactly that
        reach_far = [(entry, far + 0.01, entry - 0.02, entry)] + quiet(entry, 10)
        bars, _ = scenario(reach_far)
        t = bands.backtest(bars, exits="argus")["trades"][0]
        self.assertEqual(t["how"], "target")
        self.assertAlmostEqual(t["exit"], far)
        self.assertAlmostEqual(t["pts"], RR_MIN * half)
        # the stop is the same under both
        stop_bar = [(entry, entry + 0.02, entry - half - 0.01, entry)] + quiet(entry, 10)
        bars, _ = scenario(stop_bar)
        for exits in ("tool", "argus"):
            t = bands.backtest(bars, exits=exits)["trades"][0]
            self.assertEqual(t["how"], "stop")
            self.assertAlmostEqual(t["pts"], -half)

    def test_vix_gate_applies_only_to_levels_that_have_it(self):
        base = breach_closes()
        entry = base[SIG]
        mid, _ = geometry(base)
        post = [(entry, mid + 0.01, entry - 0.02, entry)] + quiet(entry, 10)
        bars, _ = scenario(post)
        seen = []

        def calm(flag):
            def f(ts):
                seen.append(ts)
                return flag
            return f

        self.assertEqual(bands.backtest(bars, level=1, vix_calm_at=calm(False))["n"], 0)
        self.assertEqual(seen, [bars[SIG]["time"]])       # asked about the signal bar
        self.assertEqual(bands.backtest(bars, level=1, vix_calm_at=calm(True))["n"], 1)
        self.assertEqual(bands.backtest(bars, level=1, vix_calm_at=calm(None))["n"], 1)
        self.assertEqual(bands.backtest(bars, level=1)["n"], 1)
        self.assertEqual(bands.backtest(bars, level=2, vix_calm_at=calm(False))["n"], 1)

    def test_not_enough_bars_is_an_empty_result(self):
        r = bands.backtest(sig_bars()[:bands.START])
        self.assertEqual(r["n"], 0)
        self.assertEqual(r["trades"], [])
        self.assertEqual(set(r), {"n", "wins", "win_rate", "avg_pts", "net_pts",
                                  "total_net", "profit_factor", "exits", "trades"})

    def test_bad_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            bands.backtest(sig_bars(), level=9)
        with self.assertRaises(ValueError):
            bands.backtest(sig_bars(), exits="hold")


def alternating_bars(n=700, start=None):
    """Bars opening at 100 with a 99.5-100.5 range, closing alternately at
    100.5 / 99.5. The band is 1.0 either side of 100, so half = 1.0: the
    stop (entry -/+ 1.0) and the argus target (entry +/- 2.0) are never
    reached, and every trade with argus exits ends on the clock."""
    start = start or datetime(2026, 2, 2, 0, 0, tzinfo=NY).astimezone(UTC)
    out = []
    for j in range(n):
        c = 100.0 + 0.5 * (-1) ** j
        out.append(bar(start + timedelta(minutes=15 * j), 100.0, 100.5, 99.5, c))
    return out


class RandomBaselineTests(unittest.TestCase):
    SHAPE = {"n", "wins", "win_rate", "avg_pts", "net_pts", "total_net",
             "profit_factor", "exits", "trades"}

    def test_same_shape_as_backtest(self):
        bars = alternating_bars()
        r = bands.random_baseline(bars, 20, level=1, exits="argus")
        self.assertEqual(set(r), self.SHAPE)
        self.assertEqual(set(r), set(bands.backtest(bars)))
        self.assertEqual(set(r["exits"]), {"target", "stop", "time", "eod"})
        self.assertGreater(r["n"], 0)
        self.assertLessEqual(r["n"], 20)
        for t in r["trades"]:
            self.assertEqual(set(t), {"time", "side", "entry", "exit", "how", "pts"})
            self.assertIn(t["side"], (1, -1))

    def test_same_seed_same_result_other_seed_other_result(self):
        bars = alternating_bars()
        a = bands.random_baseline(bars, 10000, exits="argus", seed=7)
        b = bands.random_baseline(bars, 10000, exits="argus", seed=7)
        c = bands.random_baseline(bars, 10000, exits="argus", seed=8)
        self.assertEqual(a, b)
        self.assertNotEqual([t["side"] for t in a["trades"]],
                            [t["side"] for t in c["trades"]])
        d = bands.random_baseline(bars, 30, exits="argus", seed=1)
        e = bands.random_baseline(bars, 30, exits="argus", seed=2)
        self.assertNotEqual([t["time"] for t in d["trades"]],
                            [t["time"] for t in e["trades"]])

    def test_picks_both_sides(self):
        r = bands.random_baseline(alternating_bars(), 10000, exits="argus")
        self.assertEqual({t["side"] for t in r["trades"]}, {1, -1})

    def test_one_trade_at_a_time(self):
        # every bar in the window is a candidate; without the rule entries
        # would be 15 minutes apart. Every trade runs the full 2h hold.
        r = bands.random_baseline(alternating_bars(), 10000, exits="argus")
        times = [t["time"] for t in r["trades"]]
        self.assertGreater(len(times), 3)
        self.assertEqual(times, sorted(times))
        self.assertEqual({t["how"] for t in r["trades"]}, {"time"})
        for a, b in zip(times, times[1:]):
            self.assertGreaterEqual(b - a, timedelta(hours=2))

    def test_entries_are_inside_the_level_window(self):
        bars = alternating_bars()
        for level, (first, last) in ((1, (600, 945)), (5, (585, 950))):
            r = bands.random_baseline(bars, 10000, level=level, exits="argus")
            for t in r["trades"]:
                # entry is the bar AFTER the signal bar, so one bar later
                m = bands.ny_minutes(t["time"])
                self.assertGreaterEqual(m, first + 15)
                self.assertLessEqual(m, last + 15)

    def test_entry_is_the_next_bars_open(self):
        bars = alternating_bars()
        by_time = {b["time"]: b for b in bars}
        r = bands.random_baseline(bars, 40, exits="argus", seed=3)
        for t in r["trades"]:
            self.assertEqual(t["entry"], by_time[t["time"]]["open"])

    def test_pts_follow_the_side_and_net_the_spread(self):
        r = bands.random_baseline(alternating_bars(), 40, exits="argus", spread=0.5)
        for t in r["trades"]:
            self.assertAlmostEqual(t["pts"], t["side"] * (t["exit"] - t["entry"]))
        self.assertAlmostEqual(r["net_pts"], r["avg_pts"] - 0.5)
        self.assertAlmostEqual(r["total_net"], sum(t["pts"] for t in r["trades"]) - r["n"] * 0.5)

    def test_zero_trades_and_short_data(self):
        self.assertEqual(bands.random_baseline(alternating_bars(), 0)["n"], 0)
        self.assertEqual(bands.random_baseline(alternating_bars(50), 10)["n"], 0)

    def test_bad_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            bands.random_baseline(alternating_bars(), 5, level=0)
        with self.assertRaises(ValueError):
            bands.random_baseline(alternating_bars(), 5, exits="hold")


class SourceHygieneTests(unittest.TestCase):
    def test_no_unicode_dashes_in_the_module(self):
        src = pathlib.Path(bands.__file__).read_text(encoding="utf-8")
        self.assertFalse([c for c in src if 0x2010 <= ord(c) <= 0x2015])


if __name__ == "__main__":
    unittest.main()
