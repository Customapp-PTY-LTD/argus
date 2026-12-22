"""The VIX regime input: calm means the latest 15m close is at or below the
median of the trailing 60 sessions of 15m closes - a historical comparison,
not a forecast. The critic records it as INFO or WARN and never blocks on it.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: Yahoo and the database are fakes.
"""

import datetime
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import critic, vix  # noqa: E402

WINDOW = vix.SESSION_BARS * vix.TRAILING_SESSIONS
BASE = datetime.datetime(2026, 11, 2, 14, 30, tzinfo=datetime.timezone.utc)


def make_rows(symbol, closes_newest_first, start=BASE):
    """market_candles rows for `symbol`, 15 minutes apart, newest first."""
    n = len(closes_newest_first)
    return [{"symbol": symbol, "timeframe": "15m",
             "time": (start + datetime.timedelta(minutes=15 * (n - 1 - i))
                      ).isoformat(),
             "close": c}
            for i, c in enumerate(closes_newest_first)]


class FakeSupabase:
    """Serves market_candles through select_all the way PostgREST would
    (filter, order, limit); everything else the critic reads is empty."""

    def __init__(self, candles=(), sides=()):
        self.candles = list(candles)
        self.sides = list(sides)
        self.inserted = []
        self.select_all_calls = []

    def select_all(self, table, filters=None, columns="*", order=None,
                   limit=None):
        self.select_all_calls.append((table, filters, columns, order, limit))
        rows = [r for r in self.candles
                if all(r.get(k) == v for k, v in (filters or {}).items())]
        if order == "time.desc":
            rows.sort(key=lambda r: r["time"], reverse=True)
        return rows[:limit] if limit else rows

    def select(self, table, filters=None, columns="*", **kw):
        if table == "trades" and columns == "side":
            return [{"side": s} for s in self.sides][: kw.get("limit", 1000)]
        return []

    def select_one(self, *a, **k):
        return {}

    def insert(self, table, row, on_conflict=None, merge=False):
        self.inserted.append((table, row))


def vix_db(last, others, n=400, symbol="^VIX"):
    return FakeSupabase(make_rows(symbol, [last] + [others] * (n - 1)))


class ShapeRowsTests(unittest.TestCase):
    PAYLOAD = {"chart": {"result": [{
        "timestamp": [1700000000, 1700000900, 1700001800, 1700002700],
        "indicators": {"quote": [{
            "open": [16.0, None, 16.2, 16.3],
            "high": [16.5, 16.6, 16.4, 16.4],
            "low": [15.9, 16.0, 16.1, 16.2],
            "close": [16.2, 16.3, None, 16.35],
            "volume": [0, 0, None, 0],
        }]}}]}}

    def test_a_bar_with_a_null_price_is_skipped(self):
        rows = vix.shape_rows("^VIX", "15m", self.PAYLOAD)
        # bar 1 has a null open, bar 2 a null close: only bars 0 and 3 remain
        self.assertEqual([r["close"] for r in rows], [16.2, 16.35])

    def test_rows_carry_the_symbol_timeframe_and_iso_utc_time(self):
        rows = vix.shape_rows("^VXN", "1h", self.PAYLOAD)
        self.assertEqual(rows[0], {
            "symbol": "^VXN", "timeframe": "1h",
            "time": "2023-11-14T22:13:20+00:00",
            "open": 16.0, "high": 16.5, "low": 15.9, "close": 16.2,
            "tick_volume": 0})
        # rows[1] is the fourth bar (the two before it were skipped): +2700s
        self.assertEqual(rows[1]["time"], "2023-11-14T22:58:20+00:00")

    def test_missing_volume_is_none_not_an_error(self):
        payload = {"chart": {"result": [{
            "timestamp": [1700000000],
            "indicators": {"quote": [{
                "open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5]}]}}]}}
        rows = vix.shape_rows("^VIX", "15m", payload)
        self.assertIsNone(rows[0]["tick_volume"])

    def test_an_empty_payload_is_no_rows(self):
        self.assertEqual(vix.shape_rows("^VIX", "15m", {"chart": {"result": None}}),
                         [])


class RegimeTests(unittest.TestCase):
    def test_an_unmapped_instrument_is_unknown_and_reads_nothing(self):
        db = FakeSupabase()
        self.assertIsNone(vix.regime(db, "XAUUSDm"))
        self.assertEqual(db.select_all_calls, [])

    def test_fewer_than_min_rows_is_unknown_not_calm(self):
        db = vix_db(10.0, 20.0, n=vix.MIN_ROWS - 1)
        self.assertIsNone(vix.regime(db, "US500m"))

    def test_exactly_min_rows_is_enough(self):
        db = vix_db(10.0, 20.0, n=vix.MIN_ROWS)
        self.assertIsNotNone(vix.regime(db, "US500m"))

    def test_a_last_close_under_the_median_is_calm(self):
        db = vix_db(16.2, 18.1)
        r = vix.regime(db, "US500m")
        self.assertEqual(r["symbol"], "^VIX")
        self.assertEqual(r["last"], 16.2)
        self.assertEqual(r["median"], 18.1)
        self.assertTrue(r["calm"])
        self.assertEqual(r["n"], 400)
        self.assertEqual(r["last_at"], db.candles[0]["time"])

    def test_a_last_close_over_the_median_is_not_calm(self):
        r = vix.regime(vix_db(24.3, 18.1), "US500m")
        self.assertEqual(r["median"], 18.1)
        self.assertFalse(r["calm"])

    def test_equal_to_the_median_counts_as_calm(self):
        r = vix.regime(vix_db(18.1, 18.1), "US500m")
        self.assertTrue(r["calm"])

    def test_instruments_map_to_their_own_index(self):
        db = FakeSupabase(make_rows("^VXN", [30.0] + [20.0] * 299)
                          + make_rows("^VIX", [10.0] * 300))
        r = vix.regime(db, "USTECm")
        self.assertEqual((r["symbol"], r["last"], r["calm"]), ("^VXN", 30.0, False))
        self.assertEqual(vix.regime(db, "US30m")["symbol"], "^VIX")

    def test_only_the_newest_window_is_read(self):
        # 1560 recent closes at 10, 1560 older closes at 50: reading the
        # whole store would give a median of 30, the trailing window 10.
        recent = make_rows("^VIX", [10.0] * WINDOW)
        old = make_rows("^VIX", [50.0] * WINDOW,
                        start=BASE - datetime.timedelta(days=365))
        db = FakeSupabase(old + recent)
        r = vix.regime(db, "US500m")
        self.assertEqual(r["median"], 10.0)
        self.assertEqual(r["n"], WINDOW)
        table, filters, columns, order, limit = db.select_all_calls[0]
        self.assertEqual((table, filters, columns, order, limit),
                         ("market_candles",
                          {"symbol": "^VIX", "timeframe": "15m"},
                          "time,close", "time.desc", WINDOW))

    def test_the_newest_row_is_the_last_close(self):
        db = FakeSupabase(make_rows("^VIX", [99.0] + [10.0] * 299))
        self.assertEqual(vix.regime(db, "US500m")["last"], 99.0)


class RefreshTests(unittest.TestCase):
    def test_refresh_upserts_both_indices_in_chunks_and_counts_rows(self):
        bars = {"^VIX": [{"symbol": "^VIX", "i": i} for i in range(1100)],
                "^VXN": [{"symbol": "^VXN", "i": i} for i in range(5)]}
        inserts = []

        class Recorder:
            def insert(self, table, values, on_conflict=None, merge=False):
                inserts.append((table, len(values), on_conflict, merge))

        with mock.patch.object(
                vix, "fetch_bars",
                side_effect=lambda sym, interval, range_: bars[sym]) as fetch:
            total = vix.refresh(Recorder())
        self.assertEqual(total, 1105)
        self.assertEqual(fetch.call_args_list,
                         [mock.call("^VIX", "15m", "5d"),
                          mock.call("^VXN", "15m", "5d")])
        self.assertEqual([n for _, n, _, _ in inserts], [500, 500, 100, 5])
        for table, _, on_conflict, merge in inserts:
            self.assertEqual(table, "market_candles")
            self.assertEqual(on_conflict, "symbol,timeframe,time")
            self.assertTrue(merge)

    def test_a_fetch_failure_propagates(self):
        with mock.patch.object(vix, "fetch_bars", side_effect=OSError("down")):
            with self.assertRaises(OSError):
                vix.refresh(FakeSupabase())


class VixRegimeCheckTests(unittest.TestCase):
    CALM = {"symbol": "^VIX", "last": 16.2, "last_at": "t", "median": 18.1,
            "calm": True, "n": 1560}
    NOT_CALM = {"symbol": "^VIX", "last": 24.3, "last_at": "t",
                "median": 18.1, "calm": False, "n": 1560}

    def check(self, **patch_kw):
        with mock.patch.object(vix, "regime", **patch_kw):
            return critic._vix_regime(FakeSupabase(), "US500m")

    def test_no_history_is_info_unknown(self):
        f = self.check(return_value=None)
        self.assertEqual((f.check, f.severity), ("vix_regime", critic.INFO))
        self.assertEqual(
            f.finding,
            "VIX regime unknown for US500m (no 15m VIX history yet)")
        self.assertEqual(f.evidence, {})
        self.assertFalse(f.blocking)

    def test_a_failing_lookup_is_info_unknown_not_an_exception(self):
        f = self.check(side_effect=RuntimeError("db down"))
        self.assertEqual(f.severity, critic.INFO)
        self.assertIn("unknown", f.finding)
        self.assertFalse(f.blocking)

    def test_calm_is_info(self):
        f = self.check(return_value=self.CALM)
        self.assertEqual(f.severity, critic.INFO)
        self.assertEqual(
            f.finding,
            "^VIX 16.2 at or below its 60-session median 18.1: calm regime")
        self.assertEqual(f.evidence, {"symbol": "^VIX", "last": 16.2,
                                      "median": 18.1, "calm": True, "n": 1560})
        self.assertFalse(f.blocking)

    def test_not_calm_is_a_warn_and_never_a_block(self):
        f = self.check(return_value=self.NOT_CALM)
        self.assertEqual(f.severity, critic.WARN)
        self.assertEqual(
            f.finding,
            "^VIX 24.3 above its 60-session median 18.1: the fade rule's "
            "own gate would stand aside")
        self.assertEqual(f.evidence, {"symbol": "^VIX", "last": 24.3,
                                      "median": 18.1, "calm": False, "n": 1560})
        self.assertFalse(f.blocking)


class ReviewTradeTests(unittest.TestCase):
    RULES = {"critic_enabled": True}

    def review(self, db):
        return critic.review_trade(
            db, self.RULES, symbol="US500m", side="short", price=7500.0,
            stop_loss=7517.0, take_profit=7466.0, lots=0.28,
            contract_size=None, equity=None)

    def baseline_blocking(self):
        """Blocking check names with the new check taken out of the list."""
        with mock.patch.object(critic, "_vix_regime", return_value=None):
            return sorted(f.check for f in self.review(
                FakeSupabase(sides=["short"] * 20)) if f.blocking)

    def test_the_blocking_set_is_what_it_was_before_the_check_existed(self):
        # The fake has no brain state, so stale_brain refuses; that is the
        # whole pre-change blocking set for this trade.
        self.assertEqual(self.baseline_blocking(), ["stale_brain"])

    def test_a_not_calm_regime_is_recorded_and_changes_nothing_else(self):
        db = vix_db(24.3, 18.1, n=300)
        db.sides = ["short"] * 20
        findings = self.review(db)
        flagged = [f for f in findings if f.check == "vix_regime"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].severity, critic.WARN)
        self.assertEqual(sorted(f.check for f in findings if f.blocking),
                         self.baseline_blocking())
        self.assertNotIn("vix_regime", [f.check for f in findings if f.blocking])
        self.assertTrue(any(t == "reviews" and r["check_name"] == "vix_regime"
                            and r["severity"] == critic.WARN
                            for t, r in db.inserted))

    def test_a_calm_regime_is_info(self):
        db = vix_db(16.2, 18.1, n=300)
        db.sides = ["short"] * 20
        findings = self.review(db)
        flagged = [f for f in findings if f.check == "vix_regime"]
        self.assertEqual([f.severity for f in flagged], [critic.INFO])
        self.assertEqual(sorted(f.check for f in findings if f.blocking),
                         self.baseline_blocking())

    def test_no_vix_history_is_unknown_and_changes_nothing_else(self):
        db = FakeSupabase(sides=["short"] * 20)
        findings = self.review(db)
        flagged = [f for f in findings if f.check == "vix_regime"]
        self.assertEqual([f.severity for f in flagged], [critic.INFO])
        self.assertIn("unknown", flagged[0].finding)
        self.assertEqual(sorted(f.check for f in findings if f.blocking),
                         self.baseline_blocking())

    def test_a_database_without_select_all_does_not_break_the_review(self):
        class NoSelectAll(FakeSupabase):
            select_all = None   # calling it raises TypeError

        findings = self.review(NoSelectAll(sides=["short"] * 20))
        flagged = [f for f in findings if f.check == "vix_regime"]
        self.assertEqual([f.severity for f in flagged], [critic.INFO])


if __name__ == "__main__":
    unittest.main()
