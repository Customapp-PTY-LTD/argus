"""Rands per point: lots mean nothing to the owner, rands per point do.

Shares tests/fixtures/rand_per_point.json with tests/portal/rand-per-point.test.js
so the Python and the portal versions of the sum cannot drift apart.

Run:  .venv/bin/python -m unittest discover -s tests -v
"""

import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import money  # noqa: E402

FIXTURE = json.loads(
    (pathlib.Path(__file__).resolve().parent / "fixtures" / "rand_per_point.json").read_text())


class FactorTests(unittest.TestCase):
    def test_matches_the_shared_fixture(self):
        self.assertEqual(money.factors_from_closed(FIXTURE["rows"]), FIXTURE["factors"])

    def test_a_tiny_move_is_too_noisy_to_learn_from(self):
        rows = [{"instrument": "X", "side": "long", "lots": 1, "entry": 100,
                 "exit": 101, "pnl": 99.0}] * 5
        self.assertEqual(money.factors_from_closed(rows), {})

    def test_too_few_samples_means_unknown_not_a_borrowed_guess(self):
        rows = [{"instrument": "US30m", "side": "long", "lots": 0.05, "entry": 50000,
                 "exit": 50100, "pnl": 82.0}] * (money.MIN_SAMPLES - 1)
        self.assertEqual(money.factors_from_closed(rows), {})

    def test_open_and_malformed_rows_are_skipped(self):
        rows = [{"instrument": "X", "side": "long", "lots": 1, "entry": 100,
                 "exit": None, "pnl": 5},
                {"instrument": "X"}, {}, {"lots": "n/a"}]
        self.assertEqual(money.factors_from_closed(rows), {})

    def test_a_losing_trade_counts_the_same_as_a_winning_one(self):
        rows = [{"instrument": "X", "side": "long", "lots": 1, "entry": 100,
                 "exit": 90, "pnl": -165.0}] * 3
        self.assertEqual(money.factors_from_closed(rows), {"X": 16.5})

    def test_one_outlier_does_not_move_the_median(self):
        good = {"instrument": "X", "side": "long", "lots": 1, "entry": 100,
                "exit": 110, "pnl": 165.0}
        bad = dict(good, pnl=900.0)
        self.assertEqual(money.factors_from_closed([good, good, bad]), {"X": 16.5})


class RandPerPointTests(unittest.TestCase):
    def test_matches_the_shared_cases(self):
        for case in FIXTURE["cases"]:
            got = money.rand_per_point(case["lots"], case["instrument"], FIXTURE["factors"])
            if case["expect"] is None:
                self.assertIsNone(got, case)
            else:
                self.assertAlmostEqual(got, case["expect"], places=9, msg=str(case))

    def test_doubling_the_size_doubles_the_figure(self):
        one = money.rand_per_point(0.14, "US500m", {"US500m": 16.5})
        two = money.rand_per_point(0.28, "US500m", {"US500m": 16.5})
        self.assertAlmostEqual(two, one * 2, places=9)

    def test_no_factors_at_all_is_unknown(self):
        self.assertIsNone(money.rand_per_point(0.14, "US500m", None))
        self.assertIsNone(money.rand_per_point(None, "US500m", {"US500m": 16.5}))


class FakeDb:
    """Answers the report's queries: a record of closed trades (a point is
    worth R16.5 per lot), one trade today and one still open, at 0.28 lots."""

    def select_one(self, *a, **k):
        return {}

    def select(self, table, filters=None, columns="*", **k):
        filters = filters or {}
        if table != "trades":
            return []
        if filters.get("closed_at") == "not.is.null":
            return FIXTURE["rows"] + [
                {"instrument": "US500m", "side": "long", "lots": 0.28, "entry": 7000,
                 "exit": 7010, "pnl": 46.2}] * 3
        base = {"instrument": "US500m", "side": "long", "lots": 0.28, "entry": 7000,
                "pnl": 12.5, "opened_at": "2026-10-28T12:00:00+00:00"}
        if "closed_at" in filters and filters["closed_at"] is None:
            return [dict(base)]
        return [dict(base, exit=7010, hold_hours=0.5,
                     closed_at="2026-10-28T12:30:00+00:00")]

    def insert(self, *a, **k):
        pass


class EmailTests(unittest.TestCase):
    def setUp(self):
        from argus import report
        self.report = report
        self.html = report.render_html(report.gather(FakeDb()))

    def test_the_email_shows_rands_per_point_not_lots(self):
        self.assertIn("R4.62/pt", self.html)            # 0.28 lots x R16.5
        self.assertIn("per point", self.html)
        self.assertNotIn(">lots<", self.html)
        self.assertNotIn(">0.28<", self.html)
        self.assertNotIn("long 0.28 @", self.html)

    def test_an_unknown_instrument_shows_a_dash_not_a_guess(self):
        self.assertEqual(self.report._per_point({"rpp": None}), "&mdash;")
        self.assertEqual(self.report._per_point({}), "&mdash;")
        self.assertEqual(self.report._per_point({"rpp": 4.62}), "R4.62/pt")

    def test_load_factors_reads_the_closed_trade_record(self):
        self.assertEqual(money.load_factors(FakeDb()).get("US500m"), 16.5)


if __name__ == "__main__":
    unittest.main()
