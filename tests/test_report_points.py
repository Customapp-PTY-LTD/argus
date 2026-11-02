"""The point count on the daily report email.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network, no database: gather() reads from an in-memory fake.

The fixture is the ten trades of the 2026-10-30 report, so the numbers can be
checked by hand against the email the owner actually received: ten US500m
shorts netting +53.84 points and R251.87.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import report  # noqa: E402

# side, entry, exit, pnl, hold_hours
DAY = [
    ("short", 7641.38, 7636.02, 25.03, 0.5),
    ("short", 7604.88, 7618.12, -62.03, 0.23),
    ("short", 7628.37, 7617.77, 49.58, 0.52),
    ("short", 7617.62, 7606.78, 50.77, 0.57),
    ("short", 7606.63, 7602.27, 20.40, 0.5),
    ("short", 7603.63, 7587.78, 74.22, 0.52),
    ("short", 7581.13, 7581.78, -3.01, 0.5),
    ("short", 7581.13, 7560.53, 96.50, 0.52),
    ("short", 7559.38, 7545.77, 63.70, 0.52),
    ("short", 7542.63, 7556.12, -63.29, 0.37),
]


def trade(side, entry, exit_, pnl, hold, closed=True):
    return {"instrument": "US500m", "side": side, "lots": 0.28,
            "entry": entry, "exit": exit_ if closed else None,
            "pnl": pnl if closed else None, "hold_hours": hold,
            "opened_at": "2026-10-30T09:00:00+00:00",
            "closed_at": "2026-10-30T09:30:00+00:00" if closed else None}


class FakeSupabase:
    """Answers only the reads gather() makes for the trades."""

    def __init__(self, trades):
        self.trades = trades

    def select_one(self, table, filters=None, columns="*"):
        return {}

    def select(self, table, filters=None, columns="*", order=None, limit=None,
               offset=None):
        f = filters or {}
        if table == "trades" and f.get("origin") == "bot" and "opened_at" in f:
            return [dict(t) for t in self.trades]
        return []


def day_report(trades):
    d = report.gather(FakeSupabase(trades))
    return d, report.render_html(d)


class PointsMath(unittest.TestCase):
    def test_a_short_gains_when_price_falls_and_a_long_when_it_rises(self):
        self.assertAlmostEqual(report._points(trade("short", 7641.38, 7636.02, 0, 0)), 5.36)
        self.assertAlmostEqual(report._points(trade("short", 7604.88, 7618.12, 0, 0)), -13.24)
        self.assertAlmostEqual(report._points(trade("long", 7600.0, 7612.5, 0, 0)), 12.5)
        self.assertAlmostEqual(report._points(trade("long", 7600.0, 7590.0, 0, 0)), -10.0)

    def test_an_open_or_incomplete_trade_has_no_points(self):
        self.assertIsNone(report._points(trade("short", 7600.0, None, 0, 0, closed=False)))
        self.assertIsNone(report._points({"side": "long", "exit": 1}))
        self.assertIsNone(report._points({"side": "long", "entry": "x", "exit": 1}))

    def test_points_are_signed_with_ascii_characters(self):
        self.assertEqual(report._pts(5.36), "+5.36")
        self.assertEqual(report._pts(-13.24), "-13.24")
        self.assertEqual(report._pts(0), "+0.00")
        self.assertEqual(report._pts(1234.5), "+1,234.50")
        self.assertEqual(report._pts(None), "&mdash;")


class GatherPoints(unittest.TestCase):
    def test_the_days_net_matches_the_trades_by_hand(self):
        d, _ = day_report([trade(*t) for t in DAY])
        self.assertEqual(len(d["trades"]), 10)
        self.assertAlmostEqual(d["points_today"], 53.84)
        self.assertAlmostEqual(d["realized_today"], 251.87)
        self.assertAlmostEqual(d["trades"][0]["pts"], 5.36)

    def test_an_open_trade_is_excluded_from_the_net(self):
        rows = [trade(*DAY[0]), trade("short", 7600.0, None, None, None, closed=False)]
        d, _ = day_report(rows)
        self.assertAlmostEqual(d["points_today"], 5.36)
        self.assertIsNone(d["trades"][1]["pts"])

    def test_no_closed_trades_means_no_net_not_a_false_zero(self):
        self.assertIsNone(day_report([])[0]["points_today"])
        open_only = [trade("short", 7600.0, None, None, None, closed=False)]
        self.assertIsNone(day_report(open_only)[0]["points_today"])


class RenderedEmail(unittest.TestCase):
    def test_the_trade_table_has_a_points_column_with_each_trades_figure(self):
        _, html = day_report([trade(*t) for t in DAY])
        self.assertIn(">points</th>", html)
        for figure in ("+5.36", "-13.24", "+10.60", "+10.84", "+4.36",
                       "+15.85", "-0.65", "+20.60", "+13.61", "-13.49"):
            self.assertIn(f">{figure}</td>", html, figure)

    def test_the_net_row_and_the_header_carry_the_days_points(self):
        _, html = day_report([trade(*t) for t in DAY])
        self.assertIn("net</td>", html)
        self.assertIn(">+53.84</td>", html)                 # the net row
        self.assertIn("+53.84 points", html)                # beside "realized"
        self.assertIn("R251.87", html)

    def test_columns_line_up(self):
        # 8 header cells; the net row is colspan 5 + 3 cells, so it is 8 wide too
        _, html = day_report([trade(*t) for t in DAY])
        self.assertEqual(html.count("<th "), 8)
        net_row = html[html.index('colspan="5"'):]
        net_row = net_row[:net_row.index("</tr>")]
        # the slice starts inside the label cell, so what follows is the
        # points, p&l and held cells
        self.assertEqual(net_row.count("<td"), 3)

    def test_no_closed_trades_shows_no_net_row_and_no_points_in_the_header(self):
        _, html = day_report([])
        self.assertNotIn("net</td>", html)
        self.assertNotIn(" points", html)
        self.assertIn("No trades today.", html)

    def test_an_open_trade_shows_a_dash_not_a_number(self):
        rows = [trade(*DAY[0]), trade("short", 7600.0, None, None, 0.1, closed=False)]
        _, html = day_report(rows)
        self.assertIn(">+5.36</td>", html)
        self.assertIn(">&mdash;</td>", html)


if __name__ == "__main__":
    unittest.main()
