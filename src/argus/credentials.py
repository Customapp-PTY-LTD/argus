"""The MetaApi key desk - the bot's half of "paste the key in the portal".

The MetaApi token is a JWT - 90 days unless it was made unlimited (no `exp`
claim) - and renewing it used to mean editing the whole settings file in SSM
and redeploying the box. Now the Settings page files
the new key in `credential_submissions` (insert-only for portal users - they
can never read a key back), and this module picks it up:

  * `CredentialDesk.process()` runs every few seconds inside the runner loop,
    including while the broker is down - which is exactly when an expired key
    needs replacing. It rejects a malformed or already-expired key, applies a
    good one, and blanks the token on the rows it supersedes.
  * `overlay_portal_token()` runs in `config.load()`, so the runner, the
    healthcheck, the trading CLI and the scripts all see the same token with
    no per-site changes.

Precedence: the last key applied from the portal wins unless it has expired,
in which case the key in settings.toml (SSM) is used. Everything here degrades
to "settings.toml only" while the migration is not applied or the database is
unreachable - the broker connection must never depend on this.

A key is never printed or logged here.
"""

import base64
import datetime
import json
import re
import time
from dataclasses import dataclass

from .storage.supabase_client import SupabaseClient, SupabaseError

PROVIDER = "metaapi"
MAX_TOKEN_LEN = 8192
POLL_EVERY_S = 15
UNPROVISIONED_RETRY_S = 600
_JWT_SHAPE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")

TABLE = "credential_submissions"


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def token_expiry(token: str, now: datetime.datetime | None = None):
    """(expiry, whole days left) of a MetaApi JWT, or (None, None) if it
    cannot be read. The signature is not checked - only MetaApi can do that."""
    try:
        p = token.split(".")[1]
        p += "=" * (-len(p) % 4)
        claims = json.loads(base64.urlsafe_b64decode(p))
        exp = datetime.datetime.fromtimestamp(claims["exp"], datetime.timezone.utc)
        return exp, (exp - (now or _utc_now())).days
    except Exception:
        return None, None


def never_expires(token) -> bool:
    """True for an "unlimited" MetaApi key: a readable JWT whose payload has
    real content but no `exp` claim. False for anything unreadable or empty
    (not trusted) and for any key that carries an expiry. The signature is
    not checked - only MetaApi can do that."""
    try:
        p = token.split(".")[1]
        p += "=" * (-len(p) % 4)
        claims = json.loads(base64.urlsafe_b64decode(p))
    except Exception:
        return False
    return isinstance(claims, dict) and bool(claims) and "exp" not in claims


def check_token(token, now: datetime.datetime | None = None) -> str | None:
    """None if the key is worth trying, else the reason it is not."""
    if not isinstance(token, str) or not token.strip():
        return "no key supplied"
    if len(token) > MAX_TOKEN_LEN or not _JWT_SHAPE.match(token):
        return "not a MetaApi key (expected three dot-separated parts)"
    exp, _ = token_expiry(token, now)
    if exp is None:
        # An unlimited key has no expiry to read - that is fine. A key we
        # cannot read at all is not.
        return None if never_expires(token) else "no expiry could be read from this key"
    if exp <= (now or _utc_now()):
        return f"this key expired on {exp:%Y-%m-%d}"
    return None


def latest_portal_token(supabase: SupabaseClient) -> dict | None:
    """The newest applied portal key row, or None. Raises SupabaseError when
    the table is not there yet."""
    rows = supabase.select(
        TABLE,
        {"provider": PROVIDER, "status": "applied", "token": "not.is.null"},
        columns="id,token,token_expires,at", order="id.desc", limit=1)
    return rows[0] if rows else None


def overlay_portal_token(settings: dict) -> None:
    """Put the effective MetaApi token into settings['metaapi'] and say where
    it came from in settings['metaapi']['token_source'] ('portal' | 'settings').
    Never raises: a missing table or a database blip leaves settings.toml's
    key standing."""
    cfg = settings.setdefault("metaapi", {})
    cfg["token_source"] = "settings"
    sb = settings.get("supabase") or {}
    if not sb.get("url") or not sb.get("service_role_key"):
        return
    try:
        row = latest_portal_token(
            SupabaseClient(sb["url"], sb["service_role_key"], timeout=5.0))
    except Exception:
        return
    if row and check_token(row.get("token")) is None:
        cfg["token"] = row["token"]
        cfg["token_source"] = "portal"


@dataclass
class AppliedKey:
    token: str
    expires: datetime.datetime | None     # None = an unlimited key
    submission_id: int


class CredentialDesk:
    """Works through pending submissions. One instance per runner."""

    def __init__(self, supabase: SupabaseClient, settings: dict,
                 clock=time.monotonic):
        self._sb = supabase
        self._settings = settings
        self._clock = clock
        self._unprovisioned_until = 0.0
        self._needs_publish = True
        self._warned = False

    # ── the loop hook ───────────────────────────────────────────────────
    def process(self, broker_up: bool) -> AppliedKey | None:
        """Handle every pending submission. Returns the key applied on this
        call (the newest, if several were waiting), else None."""
        if self._clock() < self._unprovisioned_until:
            return None
        try:
            pending = self._sb.select(
                TABLE, {"provider": PROVIDER, "status": "pending"},
                columns="id,token", order="id.asc", limit=20) or []
        except SupabaseError as e:
            # Table absent (migration not applied) or a blip: ask again later,
            # and say so once - not every 15 seconds for a week.
            self._unprovisioned_until = self._clock() + UNPROVISIONED_RETRY_S
            if not self._warned:
                self._warned = True
                print(f"  credential desk unavailable (is the "
                      f"20261102010000 migration applied?): {str(e)[:160]}")
            return None
        self._warned = False

        applied = None
        for row in pending:
            applied = self._handle(row, broker_up) or applied
        if self._needs_publish:
            self.publish()
        return applied

    def _handle(self, row: dict, broker_up: bool) -> AppliedKey | None:
        now = _utc_now()
        token = row.get("token")
        reason = check_token(token, now)
        if reason:
            self._sb.update(TABLE, {"id": row["id"]}, {
                "status": "rejected", "result": reason, "token": None,
                "processed_at": now.isoformat()})
            print(f"  key submission #{row['id']} rejected: {reason}")
            return None
        expires, _ = token_expiry(token, now)
        result = ("applied - the broker is down, reconnecting now" if not broker_up
                  else "applied - the broker is connected and keeps its session; "
                       "the new key takes over at the next reconnect")
        self._sb.update(TABLE, {"id": row["id"]}, {
            "status": "applied",
            "token_expires": expires.isoformat() if expires else None,
            "result": result, "processed_at": now.isoformat()})
        self._supersede_older(row["id"])
        # The desk owns the shared settings dict's key, so what publish() tells
        # the portal and what the runner reconnects with can never disagree.
        cfg = self._settings.setdefault("metaapi", {})
        cfg["token"] = token
        cfg["token_source"] = "portal"
        print(f"  key submission #{row['id']} applied "
              f"({'expires ' + format(expires, '%Y-%m-%d') if expires else 'no expiry'})")
        self._needs_publish = True
        return AppliedKey(token=token, expires=expires, submission_id=row["id"])

    def _supersede_older(self, newest_id: int) -> None:
        """Blank the token on earlier applied keys: the log keeps the event,
        not the old secret."""
        older = self._sb.select(
            TABLE, {"provider": PROVIDER, "status": "applied"}, columns="id") or []
        for row in older:
            if row["id"] != newest_id:
                self._sb.update(TABLE, {"id": row["id"]},
                                {"status": "superseded", "token": None})

    # ── what the portal may show ────────────────────────────────────────
    def publish(self) -> None:
        """Tell the portal which key is in use - expiry, source, account id.
        None of it is secret. Retried from process() until it lands."""
        cfg = self._settings.get("metaapi") or {}
        expires, _ = token_expiry(cfg.get("token") or "")
        try:
            self._sb.update("bot_status", {"id": 1}, {
                "metaapi_account_id": cfg.get("account_id") or None,
                "metaapi_token_expires": expires.isoformat() if expires else None,
                "metaapi_token_source": cfg.get("token_source", "settings")})
            self._needs_publish = False
        except SupabaseError as e:
            print(f"  could not publish key status: {str(e)[:160]}")
