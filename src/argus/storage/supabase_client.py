"""Minimal PostgREST client for the bot's database access. Stdlib only —
no SDK dependency for the little the bot needs (select / update / insert).

The bot authenticates with the service role key (bypasses RLS); the admin
portal reads the same tables with the anon key. This module is the bot-side
half of that contract.
"""

import json
import urllib.error
import urllib.parse
import urllib.request


class SupabaseError(RuntimeError):
    pass


class SupabaseClient:
    def __init__(self, url: str, service_role_key: str, timeout: float = 10.0):
        self._rest = url.rstrip("/") + "/rest/v1"
        self._timeout = timeout
        self._headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _request(self, method: str, table: str, params: dict | None = None, body=None,
                 prefer: str | None = None):
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        headers = dict(self._headers)
        if prefer:
            headers["Prefer"] = headers["Prefer"] + "," + prefer
        req = urllib.request.Request(
            f"{self._rest}/{table}{query}",
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                raw = resp.read().decode()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise SupabaseError(f"{method} {table}: HTTP {e.code} {e.read().decode()[:300]}") from e
        except urllib.error.URLError as e:
            raise SupabaseError(f"{method} {table}: {e.reason}") from e

    _FILTER_OPS = ("eq.", "neq.", "gt.", "gte.", "lt.", "lte.",
                   "like.", "ilike.", "is.", "in.", "cs.", "cd.", "not.")

    # PostgREST caps a single response at 1000 rows regardless of ?limit —
    # silently. Asking for 7200 returns 1000 with no error, which is how a
    # 1h analysis starved of bars for a month (decision log 2026-09-09).
    PAGE_MAX = 1000

    def select(self, table: str, filters: dict | None = None, columns: str = "*",
               order: str | None = None, limit: int | None = None,
               offset: int | None = None):
        """filters: value None → IS NULL; a string already prefixed with a
        PostgREST operator (gte., cs., ...) passes through; else equality.
        order: PostgREST syntax, e.g. "time.desc".
        offset: row offset, for paging past PAGE_MAX (see select_all)."""
        params = {"select": columns}
        for column, value in (filters or {}).items():
            if value is None:
                params[column] = "is.null"
            elif isinstance(value, str) and value.startswith(self._FILTER_OPS):
                params[column] = value
            else:
                params[column] = f"eq.{value}"
        if order:
            params["order"] = order
        if limit:
            params["limit"] = str(limit)
        if offset:
            params["offset"] = str(offset)
        return self._request("GET", table, params)

    def select_all(self, table: str, filters: dict | None = None,
                   columns: str = "*", order: str | None = None,
                   limit: int | None = None):
        """select(), but pages past PostgREST's 1000-row ceiling until
        `limit` rows are collected (or the table runs out). Use this
        whenever the row count you need could exceed PAGE_MAX — a plain
        select() would truncate without telling you."""
        want = limit or self.PAGE_MAX
        out: list = []
        while len(out) < want:
            page = self.select(table, filters, columns, order,
                               limit=min(self.PAGE_MAX, want - len(out)),
                               offset=len(out) or None) or []
            out.extend(page)
            if len(page) < self.PAGE_MAX:
                break
        return out[:want]

    def select_one(self, table: str, filters: dict | None = None, columns: str = "*"):
        rows = self.select(table, filters, columns)
        return rows[0] if rows else None

    def update(self, table: str, filters: dict, values: dict):
        params = {column: f"eq.{value}" for column, value in filters.items()}
        return self._request("PATCH", table, params, values)

    def insert(self, table: str, values, on_conflict: str | None = None,
               merge: bool = False):
        """values: a row dict or a list of row dicts. With on_conflict
        (comma-separated unique columns): merge=False skips duplicates,
        merge=True upserts them."""
        params = None
        headers_extra = None
        if on_conflict:
            params = {"on_conflict": on_conflict}
            headers_extra = ("resolution=merge-duplicates" if merge
                             else "resolution=ignore-duplicates")
        return self._request("POST", table, params, values, prefer=headers_extra)
