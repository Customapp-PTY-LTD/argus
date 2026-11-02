"""The MetaApi key desk: a key pasted in the portal reaches the bot.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network, no database: the Supabase client is an in-memory fake that speaks
the little PostgREST the desk uses, and the clock is injected.

What these pin down, because each one is a way the broker silently stays dead:
  * a malformed or already-expired key is REJECTED and its token blanked, not
    applied - it would otherwise replace a working key with a broken one;
  * applying a newer key blanks the token on the ones it supersedes;
  * the desk keeps working when the migration is not applied (settings.toml's
    key stands) and does not hammer the database asking;
  * the runner reconnects at once when the broker is down, and leaves a
    healthy connection alone.
"""

import base64
import datetime
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus import credentials, healthcheck  # noqa: E402
from argus.credentials import CredentialDesk, check_token, token_expiry  # noqa: E402
from argus.storage.supabase_client import SupabaseError  # noqa: E402

NOW = datetime.datetime(2026, 11, 2, 12, 0, tzinfo=datetime.timezone.utc)


def b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def make_token(days_from_now: float, salt: str = "a") -> str:
    exp = NOW + datetime.timedelta(days=days_from_now)
    return f"{b64({'alg': 'RS512'})}.{b64({'exp': int(exp.timestamp()), 's': salt})}.sig{salt}"


def make_unlimited_token(salt: str = "a") -> str:
    """An 'unlimited' MetaApi key: real claims, no `exp`."""
    return f"{b64({'alg': 'RS512'})}.{b64({'_id': 'k1', 'tokenId': salt})}.sig{salt}"


class FakeSupabase:
    """select/update over a list of dicts, with the filter shapes the desk uses:
    plain equality, and PostgREST's 'not.is.null'."""

    def __init__(self, rows=None, fail=None):
        self.rows = rows or []
        self.fail = fail                      # SupabaseError to raise on select
        self.selects = 0
        self.updates = []                     # (table, filters, values)

    def _match(self, row, filters):
        for col, want in filters.items():
            have = row.get(col)
            if want == "not.is.null":
                if have is None:
                    return False
            elif have != want:
                return False
        return True

    def select(self, table, filters=None, columns="*", order=None, limit=None, offset=None):
        self.selects += 1
        if self.fail:
            raise self.fail
        out = [dict(r) for r in self.rows if self._match(r, filters or {})]
        if order:
            col, _, direction = order.partition(".")
            out.sort(key=lambda r: r[col], reverse=direction == "desc")
        return out[:limit] if limit else out

    def update(self, table, filters, values):
        self.updates.append((table, dict(filters), dict(values)))
        if table == "credential_submissions":
            for row in self.rows:
                if self._match(row, filters):
                    row.update(values)

    def row(self, id_):
        return next(r for r in self.rows if r["id"] == id_)


def pending(id_, token):
    return {"id": id_, "provider": "metaapi", "status": "pending", "token": token}


def applied(id_, token):
    return {"id": id_, "provider": "metaapi", "status": "applied", "token": token}


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class TokenChecks(unittest.TestCase):
    def test_expiry_is_read_off_the_jwt(self):
        exp, days = token_expiry(make_token(30), NOW)
        self.assertEqual(days, 30)
        self.assertEqual(exp, NOW + datetime.timedelta(days=30))

    def test_unreadable_tokens_have_no_expiry(self):
        for junk in ("", "abc", "a.b.c", None, "a.!!!.c"):
            self.assertEqual(token_expiry(junk), (None, None), junk)

    def test_a_good_key_passes(self):
        self.assertIsNone(check_token(make_token(60), NOW))

    def test_junk_is_refused_with_a_reason(self):
        for junk, fragment in ((None, "no key"), ("  ", "no key"),
                               ("not-a-jwt", "three dot"),
                               ("a b.c.d", "three dot"),
                               ("x" * 9000 + ".b.c", "three dot"),
                               ("aaa.e30.ccc", "no expiry")):
            reason = check_token(junk, NOW)
            self.assertIsNotNone(reason, repr(junk)[:30])
            self.assertIn(fragment, reason)

    def test_an_expired_key_is_refused_and_says_when(self):
        reason = check_token(make_token(-1), NOW)
        self.assertIn("expired on 2026-11-01", reason)

    def test_account_ids_are_allowlisted(self):
        for ok in (None, "", "ee003d70-5789-477f-ad1f-8c6979ba9a81", "acct-12345678"):
            self.assertIsNone(credentials.check_account_id(ok), repr(ok))
        for bad in ("short", "../../users/x", "abc/def/ghi/jkl", "a b c d e f g h",
                    "ee003d70-5789-477f-ad1f-8c6979ba9a81\n", "x" * 65, 12345678, ["a" * 9]):
            self.assertIsNotNone(credentials.check_account_id(bad), repr(bad))

    def test_an_unlimited_key_with_no_expiry_passes(self):
        tok = make_unlimited_token()
        self.assertIsNone(check_token(tok, NOW))
        self.assertTrue(credentials.never_expires(tok))
        self.assertEqual(token_expiry(tok, NOW), (None, None))

    def test_never_expires_is_false_for_anything_we_cannot_vouch_for(self):
        b64_list = base64.urlsafe_b64encode(b"[1]").decode().rstrip("=")
        for tok in (make_token(30), "aaa.e30.ccc", "a.!!!.c", "", None,
                    f"aaa.{b64_list}.ccc"):
            self.assertFalse(credentials.never_expires(tok), repr(tok))

    def test_an_unreadable_or_empty_payload_is_still_refused(self):
        # an empty object, and a payload that is not JSON at all: not an
        # unlimited key, just junk
        for tok in ("aaa.e30.ccc", "aaa.AAAA.ccc"):
            self.assertIn("no expiry", check_token(tok, NOW))

    def test_healthcheck_reads_expiry_through_the_same_function(self):
        self.assertIs(healthcheck.token_expiry, credentials.token_expiry)


class DeskTests(unittest.TestCase):
    def _desk(self, rows, **kw):
        sb = FakeSupabase(rows, **kw)
        clock = Clock()
        settings = {"metaapi": {"token": "old", "account_id": "acct-12345678"}}
        return sb, clock, CredentialDesk(sb, settings, clock=clock), settings

    def test_a_valid_key_is_applied_and_the_portal_is_told(self):
        tok = make_token(90)
        sb, _, desk, settings = self._desk([pending(1, tok)])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=False)
        self.assertEqual(got.token, tok)
        self.assertEqual(got.submission_id, 1)
        row = sb.row(1)
        self.assertEqual(row["status"], "applied")
        self.assertIn("reconnecting now", row["result"])
        self.assertEqual(row["token_expires"], got.expires.isoformat())
        # status published for the portal: account id, expiry, source
        table, filters, values = [u for u in sb.updates if u[0] == "bot_status"][-1]
        self.assertEqual(filters, {"id": 1})
        self.assertEqual(values["metaapi_account_id"], "acct-12345678")
        # ...and it describes the NEW key, the one the runner will reconnect
        # with - not the one that was in settings before.
        self.assertEqual(values["metaapi_token_expires"], got.expires.isoformat())
        self.assertEqual(values["metaapi_token_source"], "portal")
        self.assertEqual(settings["metaapi"]["token"], tok)
        self.assertEqual(settings["metaapi"]["token_source"], "portal")

    def test_an_unlimited_key_is_applied_with_no_expiry_and_the_portal_is_told(self):
        tok = make_unlimited_token()
        sb, _, desk, settings = self._desk([pending(1, tok)])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=True)
        self.assertEqual(got.token, tok)
        self.assertIsNone(got.expires)
        row = sb.row(1)
        self.assertEqual(row["status"], "applied")
        self.assertIsNone(row["token_expires"])
        values = [u for u in sb.updates if u[0] == "bot_status"][-1][2]
        self.assertIsNone(values["metaapi_token_expires"])
        # the source is what tells the portal "reported, and it never expires"
        self.assertEqual(values["metaapi_token_source"], "portal")
        self.assertEqual(settings["metaapi"]["token"], tok)

    def test_a_key_with_a_new_account_id_applies_both_and_publishes_the_new_one(self):
        tok, new_acct = make_token(90), "ee003d70-5789-477f-ad1f-8c6979ba9a81"
        row = pending(1, tok)
        row["account_id"] = new_acct
        sb, _, desk, settings = self._desk([row])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=False)
        self.assertEqual(got.account_id, new_acct)
        self.assertEqual(settings["metaapi"]["account_id"], new_acct)
        self.assertEqual(settings["metaapi"]["token"], tok)
        self.assertEqual(sb.row(1)["account_id"], new_acct)
        values = [u for u in sb.updates if u[0] == "bot_status"][-1][2]
        self.assertEqual(values["metaapi_account_id"], new_acct)

    def test_a_connected_broker_is_told_the_account_changes_at_the_next_reconnect(self):
        row = pending(1, make_token(90))
        row["account_id"] = "ee003d70-5789-477f-ad1f-8c6979ba9a81"
        sb, _, desk, _ = self._desk([row])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            desk.process(broker_up=True)
        self.assertIn("key and account take over at the next reconnect", sb.row(1)["result"])

    def test_a_key_without_an_account_id_records_the_one_in_use_on_its_row(self):
        sb, _, desk, settings = self._desk([pending(1, make_token(90))])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=True)
        # so a restart's overlay reads the same pair, not a stale settings.toml account
        self.assertEqual(sb.row(1)["account_id"], "acct-12345678")
        self.assertEqual(got.account_id, "acct-12345678")
        self.assertEqual(settings["metaapi"]["account_id"], "acct-12345678")
        self.assertIn("new key takes over", sb.row(1)["result"])

    def test_a_malformed_account_id_rejects_the_whole_row(self):
        for bad in ("short", "../../users/x", "a b c d e f g h", "x" * 65, "ok-but-bad?"):
            row = pending(1, make_token(90))
            row["account_id"] = bad
            sb, _, desk, settings = self._desk([row])
            with mock.patch.object(credentials, "_utc_now", return_value=NOW):
                self.assertIsNone(desk.process(broker_up=False), bad)
            self.assertEqual(sb.row(1)["status"], "rejected", bad)
            self.assertIn("account id", sb.row(1)["result"], bad)
            self.assertIsNone(sb.row(1)["token"], bad)
            self.assertEqual(settings["metaapi"]["account_id"], "acct-12345678", bad)
            self.assertEqual(settings["metaapi"]["token"], "old", bad)

    def test_a_rejected_key_leaves_the_working_one_in_place(self):
        sb, _, desk, settings = self._desk([pending(1, make_token(-3))])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            desk.process(broker_up=False)
        self.assertEqual(settings["metaapi"]["token"], "old")

    def test_a_connected_broker_is_told_the_key_waits_for_the_next_reconnect(self):
        sb, _, desk, _ = self._desk([pending(1, make_token(90))])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            desk.process(broker_up=True)
        self.assertIn("next reconnect", sb.row(1)["result"])

    def test_an_expired_key_is_rejected_and_its_token_blanked(self):
        sb, _, desk, _ = self._desk([pending(1, make_token(-3))])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=False)
        self.assertIsNone(got)
        row = sb.row(1)
        self.assertEqual(row["status"], "rejected")
        self.assertIn("expired", row["result"])
        self.assertIsNone(row["token"])

    def test_junk_is_rejected_not_applied(self):
        sb, _, desk, _ = self._desk([pending(1, "garbage")])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            self.assertIsNone(desk.process(broker_up=False))
        self.assertEqual(sb.row(1)["status"], "rejected")

    def test_a_newer_key_supersedes_and_blanks_the_old_one(self):
        old, new = make_token(10, "o"), make_token(90, "n")
        sb, _, desk, _ = self._desk([applied(1, old), pending(2, new)])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=False)
        self.assertEqual(got.token, new)
        self.assertEqual(sb.row(1)["status"], "superseded")
        self.assertIsNone(sb.row(1)["token"])
        self.assertEqual(sb.row(2)["status"], "applied")
        self.assertEqual(sb.row(2)["token"], new)

    def test_with_several_waiting_the_newest_good_one_wins(self):
        a, c = make_token(40, "a"), make_token(80, "c")
        sb, _, desk, _ = self._desk(
            [pending(1, a), pending(2, "junk"), pending(3, c)])
        with mock.patch.object(credentials, "_utc_now", return_value=NOW):
            got = desk.process(broker_up=False)
        self.assertEqual(got.token, c)
        self.assertEqual(sb.row(1)["status"], "superseded")
        self.assertEqual(sb.row(2)["status"], "rejected")
        self.assertEqual(sb.row(3)["status"], "applied")

    def test_nothing_pending_does_nothing(self):
        sb, _, desk, _ = self._desk([applied(1, make_token(50))])
        self.assertIsNone(desk.process(broker_up=True))
        self.assertEqual([u for u in sb.updates if u[0] == "credential_submissions"], [])

    def test_an_unapplied_migration_degrades_quietly_and_does_not_hammer(self):
        sb, clock, desk, _ = self._desk([], fail=SupabaseError("404 relation does not exist"))
        self.assertIsNone(desk.process(broker_up=False))
        self.assertIsNone(desk.process(broker_up=False))
        self.assertEqual(sb.selects, 1)                   # second call: backing off
        clock.t += credentials.UNPROVISIONED_RETRY_S + 1
        desk.process(broker_up=False)
        self.assertEqual(sb.selects, 2)                   # asks again after the wait

    def test_status_is_published_late_if_the_columns_arrive_late(self):
        sb, _, desk, _ = self._desk([])
        real_update = sb.update

        def failing(table, filters, values):
            if table == "bot_status":
                raise SupabaseError("column does not exist")
            return real_update(table, filters, values)
        sb.update = failing
        desk.process(broker_up=True)
        self.assertTrue(desk._needs_publish)               # not lost
        sb.update = real_update
        desk.process(broker_up=True)
        self.assertFalse(desk._needs_publish)


class OverlayTests(unittest.TestCase):
    def _settings(self):
        return {"supabase": {"url": "https://x.supabase.co", "service_role_key": "k"},
                "metaapi": {"token": make_token(5, "s"), "account_id": "a"}}

    def _with_rows(self, rows):
        fake = FakeSupabase(rows)
        return mock.patch.object(credentials, "SupabaseClient", lambda *a, **k: fake)

    def test_a_valid_portal_key_outranks_settings_toml(self):
        s, portal = self._settings(), make_token(80, "p")
        with self._with_rows([applied(1, portal)]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["token"], portal)
        self.assertEqual(s["metaapi"]["token_source"], "portal")

    def test_the_portal_key_and_its_account_id_apply_together(self):
        s, portal = self._settings(), make_token(80, "p")
        row = applied(1, portal)
        row["account_id"] = "ee003d70-5789-477f-ad1f-8c6979ba9a81"
        with self._with_rows([row]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["token"], portal)
        self.assertEqual(s["metaapi"]["account_id"], "ee003d70-5789-477f-ad1f-8c6979ba9a81")

    def test_a_portal_key_without_an_account_id_keeps_the_settings_account(self):
        s = self._settings()
        with self._with_rows([applied(1, make_token(80, "p"))]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["account_id"], "a")

    def test_a_malformed_account_id_on_a_row_is_never_used(self):
        s = self._settings()
        row = applied(1, make_token(80, "p"))
        row["account_id"] = "../../users/x"
        with self._with_rows([row]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["account_id"], "a")

    def test_an_expired_portal_key_leaves_its_account_unused_too(self):
        s = self._settings()
        row = applied(1, make_token(-2, "p"))
        row["account_id"] = "ee003d70-5789-477f-ad1f-8c6979ba9a81"
        with self._with_rows([row]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["account_id"], "a")      # the settings pair, whole

    def test_an_expired_portal_key_falls_back_to_settings(self):
        s = self._settings()
        keep = s["metaapi"]["token"]
        with self._with_rows([applied(1, make_token(-2, "p"))]), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["token"], keep)
        self.assertEqual(s["metaapi"]["token_source"], "settings")

    def test_no_portal_key_leaves_settings_alone(self):
        s = self._settings()
        keep = s["metaapi"]["token"]
        with self._with_rows([]):
            credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["token"], keep)
        self.assertEqual(s["metaapi"]["token_source"], "settings")

    def test_a_database_failure_never_breaks_loading_settings(self):
        s = self._settings()
        keep = s["metaapi"]["token"]
        boom = mock.Mock(side_effect=OSError("network is down"))
        with mock.patch.object(credentials, "SupabaseClient", boom):
            credentials.overlay_portal_token(s)               # must not raise
        self.assertEqual(s["metaapi"]["token"], keep)

    def test_missing_supabase_credentials_are_not_a_crash(self):
        s = {"metaapi": {"token": "t"}}
        credentials.overlay_portal_token(s)
        self.assertEqual(s["metaapi"]["token_source"], "settings")


class RunnerHookTests(unittest.TestCase):
    def _runner(self, broker, desk):
        from argus.runner import Runner, RECONNECT_MAX_S
        r = Runner.__new__(Runner)
        r._settings = {"metaapi": {"token": "old", "account_id": "acct-12345678"}}
        r._broker = broker
        r._desk = desk
        r._last_due = {"reconnect": 12345.0}
        r._reconnect_wait = RECONNECT_MAX_S
        r._has_broker_creds = True
        return r

    def _applied(self):
        return credentials.AppliedKey(token="new", expires=NOW, submission_id=7)

    def test_a_down_broker_reconnects_at_once_with_the_new_key(self):
        from argus.runner import RECONNECT_EVERY_S
        desk = mock.Mock()
        desk.process.return_value = self._applied()
        r = self._runner(None, desk)
        r._process_credentials()
        self.assertIsNone(r._last_due["reconnect"])        # _due() reads None as "go now"
        self.assertEqual(r._reconnect_wait, RECONNECT_EVERY_S)
        desk.process.assert_called_once_with(broker_up=False)

    def test_a_healthy_connection_is_left_alone(self):
        desk = mock.Mock()
        desk.process.return_value = self._applied()
        r = self._runner(object(), desk)
        r._process_credentials()
        self.assertEqual(r._last_due["reconnect"], 12345.0)        # no forced reconnect
        desk.process.assert_called_once_with(broker_up=True)

    def test_polling_is_throttled(self):
        desk = mock.Mock()
        desk.process.return_value = None
        r = self._runner(object(), desk)
        r._last_due["credentials"] = __import__("time").monotonic()
        r._process_credentials()
        desk.process.assert_not_called()

    def test_a_desk_bug_cannot_take_the_loop_down(self):
        desk = mock.Mock()
        desk.process.side_effect = RuntimeError("boom")
        r = self._runner(None, desk)
        r._process_credentials()                              # must not raise
        desk.process.assert_called_once_with(broker_up=False)
        self.assertEqual(r._last_due["reconnect"], 12345.0)   # nothing was forced


class HealthcheckTextTests(unittest.TestCase):
    def _check(self, token, source="portal"):
        s = {"metaapi": {"token": token, "account_id": "a", "token_source": source}}
        # check() connects to the real broker (3 tries, sleeping between) -
        # stubbed, so this stays offline and instant.
        probe = mock.AsyncMock(return_value={
            "ok": True, "attempt": 1, "login": 1, "server": "s",
            "currency": "ZAR", "equity": 1.0, "balance": 1.0})
        with mock.patch.object(healthcheck, "_utc_now", return_value=NOW), \
                mock.patch.object(credentials, "_utc_now", return_value=NOW), \
                mock.patch.object(healthcheck, "probe_broker", probe):
            return healthcheck.check(s)

    def test_expiring_key_points_at_the_portal(self):
        out = self._check(make_token(3))
        self.assertTrue(any("Settings > Broker connection" in p for p in out["problems"]))

    def test_expired_key_points_at_the_portal_and_ssm(self):
        out = self._check(make_token(-2))
        text = " ".join(out["problems"])
        self.assertIn("Settings > Broker connection", text)
        self.assertIn("/argus/settings_toml", text)

    def test_an_unlimited_key_is_a_note_never_a_renewal_mail(self):
        out = self._check(make_unlimited_token())
        # (the harness has no database, so unrelated bot_status problems exist)
        self.assertEqual([p for p in out["problems"] if "token" in p.lower()], [])
        self.assertTrue(out["token_unlimited"])
        self.assertIsNone(out["token_days_left"])
        self.assertTrue(any("no expiry" in n for n in out["notes"]))
        self.assertIn("no expiry", healthcheck.render(out))
        self.assertNotIn("None days", healthcheck.render(out))

    def test_an_undecodable_key_is_still_a_problem(self):
        out = self._check("aaa.e30.ccc")
        self.assertFalse(out["token_unlimited"])
        self.assertTrue(any("could not be decoded" in p for p in out["problems"]))

    def test_the_note_names_where_the_key_came_from(self):
        out = self._check(make_token(60), source="portal")
        self.assertEqual(out["token_source"], "portal")
        self.assertTrue(any("key from the portal" in n for n in out["notes"]))


if __name__ == "__main__":
    unittest.main()
