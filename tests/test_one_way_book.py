"""one_way_book is a WARN, not a BLOCK (user, 2026-11-05).

In a one-direction sell-off every signal is a short, so as a BLOCK the check
refused all of them and the bot stood still. It is still detected and still
written to `reviews` on every attempt; it just no longer refuses the trade.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: the database is a fake.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import critic  # noqa: E402


class FakeSupabase:
    """Serves the last-20-trades query; everything else the critic reads is empty."""

    def __init__(self, sides):
        self.sides = sides
        self.inserted = []

    def select(self, table, filters=None, columns="*", **kw):
        if table == "trades" and columns == "side":
            return [{"side": s} for s in self.sides][: kw.get("limit", 1000)]
        return []

    def select_one(self, *a, **k):
        return {}

    def insert(self, table, row):
        self.inserted.append((table, row))


class OneWayBookTests(unittest.TestCase):
    def test_a_lopsided_book_flags_the_over_represented_side_as_a_warn(self):
        db = FakeSupabase(["short"] * 16 + ["long"] * 4)
        finding = critic._one_way_book(db, "short")
        self.assertIsNotNone(finding)
        self.assertEqual(finding.check, "one_way_book")
        self.assertEqual(finding.severity, critic.WARN)
        self.assertFalse(finding.blocking)
        self.assertEqual(finding.evidence["same_side"], 16)

    def test_the_opposite_side_is_not_flagged(self):
        db = FakeSupabase(["short"] * 16 + ["long"] * 4)
        self.assertIsNone(critic._one_way_book(db, "long"))

    def test_a_balanced_book_is_not_flagged(self):
        db = FakeSupabase(["short"] * 15 + ["long"] * 5)
        self.assertIsNone(critic._one_way_book(db, "short"))

    def test_too_little_history_is_not_flagged(self):
        db = FakeSupabase(["short"] * 19)
        self.assertIsNone(critic._one_way_book(db, "short"))

    def test_the_whole_review_does_not_refuse_a_trade_on_this_alone(self):
        db = FakeSupabase(["short"] * 20)
        rules = {"critic_enabled": True}
        findings = critic.review_trade(
            db, rules, symbol="US500m", side="short", price=7500.0,
            stop_loss=7517.0, take_profit=7466.0, lots=0.28,
            contract_size=None, equity=None)
        flagged = [f for f in findings if f.check == "one_way_book"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].severity, critic.WARN)
        # The fake database has no brain state, so other checks may refuse;
        # the claim under test is only that THIS one does not.
        self.assertNotIn("one_way_book",
                         [f.check for f in findings if f.blocking])
        # Still on the record: the finding is written to `reviews`.
        self.assertTrue(any(t == "reviews" and r["check_name"] == "one_way_book"
                            for t, r in db.inserted))


if __name__ == "__main__":
    unittest.main()
