"""Broker-down alerting: classification, alert timing, and the two invariants
that made the 2026-10-27 MetaApi credit outage silent.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: the clock is injected and every email send is patched.
"""

import asyncio
import datetime
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import alerts, healthcheck  # noqa: E402
from argus.alerts import BrokerWatch, DOWN_AFTER_S, REMIND_EVERY_S  # noqa: E402

# Verbatim from /var/log/argus/runner.log on the box, 2026-10-27.
CREDITS_ERR = ("ForbiddenException: To allow trading account deployment please "
               "top up your account. (24aa9bfb6fe24c308687ee0d3db1608e). Request "
               "URL: https://mt-provisioning-api-v1.agiliumtrade.agiliumtrade.ai/"
               "users/current/accounts/ee003d70/deploy")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class ClassifyTests(unittest.TestCase):
    def test_the_real_credit_error_is_credits(self):
        kind, advice = alerts.classify(CREDITS_ERR)
        self.assertEqual(kind, "credits")
        self.assertIn("top up", advice.lower())

    def test_other_layers(self):
        self.assertEqual(alerts.classify("UnauthorizedException: bad token")[0], "token")
        self.assertEqual(alerts.classify(
            "ValidationException: not able to connect to your broker")[0], "exness")
        self.assertEqual(alerts.classify("TimeoutException: timed out")[0], "metaapi")
        self.assertEqual(alerts.classify("")[0], "metaapi")
        self.assertEqual(alerts.classify(None)[0], "metaapi")

    def test_credits_wins_over_the_loose_exness_match(self):
        self.assertEqual(alerts.classify(
            "ForbiddenException: broker connect refused")[0], "credits")


class BrokerWatchTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.watch = BrokerWatch(clock=self.clock)

    def test_a_blip_never_emails(self):
        self.assertIsNone(self.watch.fail("TimeoutException: blip"))
        self.clock.advance(DOWN_AFTER_S - 60)
        self.assertIsNone(self.watch.fail("TimeoutException: blip"))
        self.assertIsNone(self.watch.ok())            # recovered, nothing was sent

    def test_first_email_at_the_threshold_and_only_once(self):
        self.watch.fail(CREDITS_ERR)
        self.clock.advance(DOWN_AFTER_S)
        subject, html = self.watch.fail(CREDITS_ERR)
        self.assertIn("CREDITS EXHAUSTED", subject)
        self.assertNotIn("STILL DOWN", subject)
        self.assertIn("top up", html.lower())
        for _ in range(5):                            # same incident, no repeats
            self.clock.advance(60)
            self.assertIsNone(self.watch.fail(CREDITS_ERR))

    def test_reminder_after_six_hours_is_marked(self):
        self.watch.fail(CREDITS_ERR)
        self.clock.advance(DOWN_AFTER_S)
        self.assertIsNotNone(self.watch.fail(CREDITS_ERR))
        self.clock.advance(REMIND_EVERY_S)
        subject, _ = self.watch.fail(CREDITS_ERR)
        self.assertIn("STILL DOWN", subject)

    def test_recovery_mail_only_after_a_down_mail(self):
        self.watch.fail(CREDITS_ERR)
        self.clock.advance(DOWN_AFTER_S)
        self.watch.fail(CREDITS_ERR)
        subject, _ = self.watch.ok()
        self.assertIn("recovered", subject)
        self.assertIsNone(self.watch.ok())            # and not twice

    def test_a_new_incident_gets_a_fresh_clock(self):
        self.watch.fail(CREDITS_ERR)
        self.clock.advance(DOWN_AFTER_S)
        self.watch.fail(CREDITS_ERR)
        self.watch.ok()
        self.clock.advance(30)
        self.assertIsNone(self.watch.fail(CREDITS_ERR))   # streak restarts at zero
        self.clock.advance(DOWN_AFTER_S)
        self.assertIsNotNone(self.watch.fail(CREDITS_ERR))

    def test_failing_flag_needs_consecutive_failures(self):
        for _ in range(alerts.FAILING_CYCLES - 1):
            self.watch.fail("x")
        self.assertFalse(self.watch.failing)
        self.watch.fail("x")
        self.assertTrue(self.watch.failing)
        self.watch.ok()
        self.assertFalse(self.watch.failing)


class CreditsRunwayTests(unittest.TestCase):
    TODAY = datetime.date(2026, 10, 27)

    def test_unset_or_garbage_is_silent(self):
        self.assertEqual(alerts.credits_days_left({}, self.TODAY), (None, None))
        self.assertEqual(alerts.credits_days_left({"metaapi": {}}, self.TODAY), (None, None))
        self.assertEqual(alerts.credits_days_left(
            {"metaapi": {"credits_until": "soon"}}, self.TODAY), (None, None))

    def test_string_and_toml_date_both_work(self):
        want = (datetime.date(2026, 11, 3), 7)
        self.assertEqual(alerts.credits_days_left(
            {"metaapi": {"credits_until": "2026-11-03"}}, self.TODAY), want)
        self.assertEqual(alerts.credits_days_left(
            {"metaapi": {"credits_until": datetime.date(2026, 11, 3)}}, self.TODAY), want)

    def test_past_date_is_non_positive(self):
        _, days = alerts.credits_days_left(
            {"metaapi": {"credits_until": "2026-10-26"}}, self.TODAY)
        self.assertEqual(days, -1)


class RunnerNotifyTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_failed_email_never_kills_the_runner(self):
        # report.send() signals a missing key / Resend rejection with
        # SystemExit, which `except Exception` does not catch.
        from argus.runner import Runner
        runner = Runner.__new__(Runner)
        runner._settings = {}
        for boom in (SystemExit("No Resend key"), RuntimeError("network")):
            with mock.patch("argus.runner.send", side_effect=boom):
                await runner._notify(("subject", "<p>body</p>"))   # must not raise

    async def test_nothing_to_say_sends_nothing(self):
        from argus.runner import Runner
        runner = Runner.__new__(Runner)
        runner._settings = {}
        with mock.patch("argus.runner.send") as sender:
            await runner._notify(None)
        sender.assert_not_called()


class RunnerConnectTests(unittest.IsolatedAsyncioTestCase):
    """The crash loop: connect() raised the SDK's ForbiddenException, which is
    not a BrokerError, so it escaped run() and systemd restarted ~2,800 times."""

    class Forbidden(Exception):
        pass

    def _runner(self, broker_cls):
        from argus.runner import Runner, RECONNECT_EVERY_S
        runner = Runner.__new__(Runner)
        runner._settings = {"metaapi": {"token": "t", "account_id": "a"}}
        runner._broker = None
        runner._watch = BrokerWatch()
        runner._reconnect_wait = RECONNECT_EVERY_S
        patcher = mock.patch("argus.runner.MetaApiBroker", broker_cls)
        patcher.start()
        self.addCleanup(patcher.stop)
        return runner

    async def test_sdk_exception_at_startup_degrades_instead_of_crashing(self):
        class Broker:
            def __init__(self, *a):
                pass

            async def connect(self):
                raise RunnerConnectTests.Forbidden("top up your account")

        runner = self._runner(Broker)
        await runner._connect_broker()                 # must not raise
        self.assertIsNone(runner._broker)
        self.assertEqual(runner._watch._streak, 1)     # the outage clock started

    async def test_success_clears_the_streak(self):
        class Broker:
            def __init__(self, *a):
                pass

            async def connect(self):
                return {"login": 1, "server": "s", "currency": "ZAR", "equity": 1.0}

        runner = self._runner(Broker)
        runner._watch.fail("earlier failure")
        await runner._connect_broker()
        self.assertIsNotNone(runner._broker)
        self.assertEqual(runner._watch._streak, 0)

    async def test_reconnect_backs_off_then_resets(self):
        from argus.runner import RECONNECT_EVERY_S, RECONNECT_MAX_S
        outcome = {"fail": True}

        class Broker:
            def __init__(self, *a):
                pass

            async def connect(self):
                if outcome["fail"]:
                    raise RunnerConnectTests.Forbidden("top up your account")
                return {"login": 1, "server": "s", "currency": "ZAR", "equity": 1.0}

        runner = self._runner(Broker)
        for _ in range(10):
            await runner._reconnect()
        self.assertEqual(runner._reconnect_wait, RECONNECT_MAX_S)   # capped
        outcome["fail"] = False
        await runner._reconnect()                       # the top-up landed
        self.assertIsNotNone(runner._broker)
        self.assertEqual(runner._reconnect_wait, RECONNECT_EVERY_S)


class HealthcheckSendTests(unittest.TestCase):
    RESULT = {
        "at": "2026-10-27T11:00:00+00:00", "problems": ["credits"], "notes": [],
        "healthy": False, "token_expires": None, "token_days_left": 30,
        "broker": {"ok": False, "layer": "credits", "detail": CREDITS_ERR},
    }

    def _run(self, send_side_effect):
        with mock.patch.object(healthcheck.config, "load", return_value={}), \
                mock.patch.object(healthcheck, "check", return_value=dict(self.RESULT)), \
                mock.patch.object(healthcheck, "send", side_effect=send_side_effect) as s:
            return healthcheck.run(), s

    def test_delivered_alert_exits_1(self):
        code, sender = self._run(None)
        self.assertEqual(code, 1)
        subject = sender.call_args[0][1]
        self.assertIn("METAAPI CREDITS EXHAUSTED", subject)

    def test_failed_send_exits_2_not_1(self):
        code, _ = self._run(SystemExit("Resend rejected the send: HTTP 403"))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
