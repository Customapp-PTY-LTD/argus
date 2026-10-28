"""The 2026-10-27 freeze: a broker call hung outside the loop's timeout and the
runner sat live-but-silent for 17 hours (no heartbeat, no log, no respawn).

Two defences are tested here: each trade attempt has its own ceiling, and a
watchdog thread exits the process when the loop stops finishing cycles.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network, no real exit: the clock and the exit function are injected.
"""

import asyncio
import pathlib
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import alerts, runner as runner_mod  # noqa: E402
from argus.watchdog import EXIT_CODE, LoopWatchdog  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class LoopWatchdogTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.exits = []
        self.told = []
        self.dog = LoopWatchdog(limit_s=600, clock=self.clock, helper_join_s=1,
                                exit_fn=self.exits.append,
                                on_wedge=self.told.append,
                                diagnose=lambda age: None)

    def test_a_live_loop_never_fires(self):
        for _ in range(50):
            self.clock.advance(300)
            self.dog.pet()
            self.assertFalse(self.dog.check())
        self.assertEqual(self.exits, [])

    def test_silent_past_the_limit_exits_with_a_restartable_code(self):
        self.clock.advance(599)
        self.assertFalse(self.dog.check())
        self.clock.advance(2)
        self.assertTrue(self.dog.check())
        self.assertEqual(self.exits, [EXIT_CODE])
        self.assertNotEqual(EXIT_CODE, 0)

    def test_the_user_is_told_how_long_it_was_stuck(self):
        self.clock.advance(700)
        self.dog.check()
        self.assertEqual(len(self.told), 1)
        self.assertAlmostEqual(self.told[0], 700, delta=1)

    def test_fires_once(self):
        self.clock.advance(700)
        self.assertTrue(self.dog.check())
        self.clock.advance(700)
        self.assertFalse(self.dog.check())
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_a_failed_email_still_exits(self):
        # report.send() signals failure with SystemExit, not an Exception.
        dog = LoopWatchdog(limit_s=10, clock=self.clock, helper_join_s=1,
                           exit_fn=self.exits.append,
                           on_wedge=mock.Mock(side_effect=SystemExit("No Resend key")))
        self.clock.advance(11)
        dog.check()
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_a_hanging_email_cannot_hold_up_the_exit(self):
        release = threading.Event()
        self.addCleanup(release.set)
        dog = LoopWatchdog(limit_s=10, clock=self.clock, helper_join_s=0.2,
                           exit_fn=self.exits.append,
                           on_wedge=lambda age: release.wait(30))
        self.clock.advance(11)
        started = time.monotonic()
        dog.check()
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.exits, [EXIT_CODE])

    def test_the_thread_fires_on_a_real_stall_and_stops_when_told(self):
        fired = threading.Event()
        dog = LoopWatchdog(limit_s=0.05, poll_s=0.01, helper_join_s=0.2,
                           exit_fn=lambda code: fired.set())
        dog.start()
        self.assertTrue(fired.wait(3))
        quiet = LoopWatchdog(limit_s=60, poll_s=0.01, exit_fn=lambda c: None)
        quiet.start()
        quiet.stop()


class RestartMessageTests(unittest.TestCase):
    def test_says_what_happened_and_that_positions_are_protected(self):
        subject, html = alerts.restart_message("The loop made no progress.")
        self.assertIn("restarting itself", subject)
        self.assertIn("no progress", html)
        self.assertIn("stop and target", html)


class FakeSupabase:
    def __init__(self):
        self.rows = []

    def select(self, *a, **k):
        return []

    def insert(self, table, row):
        self.rows.append((table, row))


def _runner():
    r = runner_mod.Runner.__new__(runner_mod.Runner)
    r._supabase = FakeSupabase()
    r._broker = object()
    r._step_strikes = 0
    r._respawn = False
    return r


class TradeAttemptTimeoutTests(unittest.IsolatedAsyncioTestCase):
    SIGNAL = {"id": 1, "symbol": "US500m", "score": 0.7, "summary": "s"}

    async def _hang(self, *a, **k):
        await asyncio.sleep(30)

    async def test_a_hung_broker_call_is_cut_off_and_logged(self):
        r = _runner()
        with mock.patch.object(runner_mod, "STEP_TIMEOUT_S", 0.05), \
                mock.patch.object(runner_mod.pilot, "consider", self._hang):
            started = time.monotonic()
            await r._try_pilot({}, self.SIGNAL)           # must come back
            self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(r._step_strikes, 1)
        self.assertFalse(r._respawn)
        detail = [row["detail"] for t, row in r._supabase.rows if t == "decisions"]
        self.assertEqual(len(detail), 1)
        self.assertIn("timed out", detail[0])
        self.assertIn("open positions", detail[0])

    async def test_three_in_a_row_stand_the_runner_down(self):
        r = _runner()
        with mock.patch.object(runner_mod, "STEP_TIMEOUT_S", 0.02), \
                mock.patch.object(runner_mod.pilot, "consider", self._hang):
            for _ in range(runner_mod.STEP_STRIKES_BEFORE_RESPAWN):
                await r._try_pilot({}, self.SIGNAL)
        self.assertTrue(r._respawn)

    async def test_a_good_attempt_clears_the_strikes(self):
        r = _runner()
        r._step_strikes = 2

        async def fine(*a, **k):
            return True

        with mock.patch.object(runner_mod.pilot, "consider", fine):
            await r._try_pilot({}, self.SIGNAL)
        self.assertEqual(r._step_strikes, 0)
        self.assertFalse(r._respawn)

    async def test_an_ordinary_broker_error_is_not_a_strike(self):
        r = _runner()

        async def boom(*a, **k):
            raise RuntimeError("rejected")

        with mock.patch.object(runner_mod.pilot, "consider", boom):
            await r._try_pilot({}, self.SIGNAL)
        self.assertEqual(r._step_strikes, 0)


if __name__ == "__main__":
    unittest.main()
