"""The daily email's critic section must show attempts that failed at the broker.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network, no database: gather() reads from an in-memory fake.

Between 2026-12-14 and 12-21 the pilot logged 480 "PILOT attempt failed at the
broker" rows while the email said "Nothing refused - no entry was attempted",
because the critic section only read the critic's own `reviews` table.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import report  # noqa: E402

NOT_FOUND = ("PILOT attempt failed at the broker: Specified symbol price not "
             "found (3d6a8bce) - will retry while conviction holds")
TIMED_OUT = ("PILOT attempt timed out after 90s at the broker - the order may "
             "or may not have been placed; check the broker's open positions")
OTHER = "PILOT attempt failed at the broker: Trade is disabled (xyz)"


class FakeSupabase:
    def __init__(self, attempts=(), reviews=()):
        self.attempts = [{"detail": d} for d in attempts]
        self.reviews = list(reviews)
        self.seen_attempt_filter = None

    def select_one(self, table, filters=None, columns="*"):
        return {}

    def select(self, table, filters=None, columns="*", order=None, limit=None,
               offset=None):
        f = filters or {}
        if table == "decisions" and "detail" in f:
            self.seen_attempt_filter = f["detail"]
            return [dict(r) for r in self.attempts]
        if table == "reviews":
            return [dict(r) for r in self.reviews]
        return []


def day(attempts=(), reviews=()):
    d = report.gather(FakeSupabase(attempts, reviews))
    return d, report.render_html(d)


class Classifying(unittest.TestCase):
    def test_each_failure_gets_a_plain_english_reason(self):
        self.assertEqual(report._attempt_failure(NOT_FOUND), "no live price from the broker")
        self.assertEqual(report._attempt_failure(TIMED_OUT), "timed out at the broker")
        self.assertEqual(report._attempt_failure(OTHER), "failed at the broker")
        self.assertEqual(report._attempt_failure(""), "failed at the broker")


class Gathering(unittest.TestCase):
    def test_attempts_are_counted_by_reason(self):
        d, _ = day([NOT_FOUND, NOT_FOUND, NOT_FOUND, TIMED_OUT, OTHER])
        self.assertEqual(d["failed_attempts"], {
            "no live price from the broker": 3,
            "timed out at the broker": 1,
            "failed at the broker": 1})

    def test_only_pilot_attempt_rows_are_asked_for(self):
        sb = FakeSupabase([NOT_FOUND])
        report.gather(sb)
        self.assertEqual(sb.seen_attempt_filter, "like.PILOT attempt*")

    def test_no_attempts_is_an_empty_dict(self):
        self.assertEqual(day()[0]["failed_attempts"], {})

    def test_the_figures_are_json_ready_for_the_written_analysis(self):
        import json
        json.dumps(day([NOT_FOUND, TIMED_OUT])[0]["failed_attempts"])


class Rendering(unittest.TestCase):
    def test_failed_attempts_replace_the_false_no_entry_line(self):
        _, html = day([NOT_FOUND] * 3 + [TIMED_OUT])
        self.assertIn("broker failed", html)
        self.assertIn("4 entries never reached the critic", html)
        self.assertIn("no live price from the broker &times;3", html)
        self.assertIn("timed out at the broker &times;1", html)
        self.assertNotIn("no entry was attempted", html)

    def test_one_failure_reads_as_singular(self):
        _, html = day([NOT_FOUND])
        self.assertIn("1 entry never reached the critic", html)

    def test_a_quiet_day_still_says_nothing_was_attempted(self):
        _, html = day()
        self.assertIn("Nothing refused", html)
        self.assertIn("no entry was attempted", html)
        self.assertNotIn("broker failed", html)

    def test_critic_refusals_and_broker_failures_show_together(self):
        review = {"check_name": "stop_inside_noise", "severity": "block",
                  "finding": "stop 13 inside the noise"}
        _, html = day([NOT_FOUND], [review, review])
        self.assertIn("broker failed", html)
        self.assertIn("stop_inside_noise", html)
        self.assertIn("&times;2", html)
        self.assertNotIn("no entry was attempted", html)


if __name__ == "__main__":
    unittest.main()
