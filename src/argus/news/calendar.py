"""US economic calendar: what will drive the market, and when.

ForexFactory's free weekly feed (no key) gives scheduled releases with
impact ratings. Argus uses it two ways:
  - the portal shows the upcoming movers (CPI, FOMC, payrolls...)
  - the pilot STANDS ASIDE in a window around high-impact USD releases —
    scheduled news moves indices violently and the whipsaw is untradeable
    for a trend model (each stand-aside is a logged decision).
"""

import datetime
import json
import urllib.request

FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
GUARD_BEFORE_MIN = 10   # no new pilot trades this long before a release...
GUARD_AFTER_MIN = 5     # ...and this long after it


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def fetch_week(timeout: float = 10.0) -> list:
    req = urllib.request.Request(FF_CALENDAR_URL, headers={
        "User-Agent": "Mozilla/5.0 (argus watch desk; calendar reader)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


class EconCalendar:
    def __init__(self, supabase):
        self._supabase = supabase

    def refresh(self) -> int:
        """Pull this week's USD events into econ_events (upsert)."""
        events = fetch_week()
        rows = []
        for ev in events:
            if (ev.get("country") or "").upper() != "USD":
                continue
            title = (ev.get("title") or "").strip()
            at = ev.get("date")
            if not title or not at:
                continue
            rows.append({
                "title": title,
                "country": "USD",
                "at": at,
                "impact": ev.get("impact") or "Low",
                "forecast": str(ev.get("forecast") or "") or None,
                "previous": str(ev.get("previous") or "") or None,
                "updated_at": _utc_now().isoformat(),
            })
        if rows:
            self._supabase.insert("econ_events", rows,
                                  on_conflict="title,at", merge=True)
        return len(rows)

    def guard_text(self) -> str | None:
        """If a high-impact USD release is inside the stand-aside window,
        describe it; else None."""
        now = _utc_now()
        rows = self._supabase.select(
            "econ_events",
            {"impact": "High",
             "at": f"gte.{(now - datetime.timedelta(minutes=GUARD_AFTER_MIN)).isoformat()}"},
            "title,at", order="at.asc", limit=3) or []
        for row in rows:
            at = datetime.datetime.fromisoformat(row["at"].replace("Z", "+00:00"))
            delta_min = (at - now).total_seconds() / 60
            if -GUARD_AFTER_MIN <= delta_min <= GUARD_BEFORE_MIN:
                when = (f"in {delta_min:.0f}m" if delta_min >= 1
                        else f"{-delta_min:.0f}m ago" if delta_min <= -1
                        else "now")
                return f"high-impact release {row['title']} ({when})"
        return None
