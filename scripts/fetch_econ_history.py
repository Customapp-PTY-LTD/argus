"""Historical US economic releases WITH the actual print, from investing.com.

The ForexFactory feed argus already uses is this-week-only and carries
forecast and previous but never `actual`. Without the actual there is no
surprise, and without a surprise a release is a schedule, not a signal -
which is why the calendar has only ever been used to stand aside.

This pulls a date range from investing.com's calendar service, which does
return the actual, and writes a flat JSON file for the study to chew on.
Nothing is written to the database: measure first, persist only if the
measurement justifies it.

Fragile by nature. investing.com moved to Next.js recently, which broke
every scraper written against the old markup, and this endpoint could go
the same way. It is a research input, not something the runner depends on.

Run:  .venv/bin/python scripts/fetch_econ_history.py \\
          --from 2021-01-01 --to 2026-10-10 --out control/reports/econ-history.json
"""

import argparse
import datetime
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo

URL = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/x-www-form-urlencoded",
    "Referer": "https://www.investing.com/economic-calendar/",
}
COUNTRY_US = 5
WINDOW_DAYS = 30          # the service truncates long ranges; page by month
PAUSE = 7.0               # investing.com returns 429 below roughly this


def _text(blob: str, pattern: str) -> str:
    m = re.search(pattern, blob, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


# investing.com renders the calendar in US Eastern regardless of the
# timeZone parameter: ADP prints at 08:15 and ISM at 10:00, which are their
# real ET release times. So day + time is parsed as America/New_York and
# converted, which handles EDT/EST without us tracking the changeover.
ET = zoneinfo.ZoneInfo("America/New_York")


def _stamp(day: str, tm: str):
    """'Monday, August 3, 2026' + '09:45' -> UTC ISO string."""
    if not day or not tm or ":" not in tm:
        return None
    try:
        d = datetime.datetime.strptime(day.split(", ", 1)[1], "%B %d, %Y").date()
        h, m = (int(x) for x in tm.split(":")[:2])
        local = datetime.datetime(d.year, d.month, d.day, h, m, tzinfo=ET)
        return local.astimezone(datetime.timezone.utc).isoformat()
    except (ValueError, IndexError):
        return None


def _num(s: str):
    """'7.271M' -> 7271000.0, '54.6' -> 54.6, '206K' -> 206000.0, '' -> None.
    Percent signs are dropped: the comparison with forecast is like-for-like
    so the unit cancels."""
    if not s:
        return None
    s = s.replace("%", "").replace(",", "").strip()
    mult = 1.0
    if s and s[-1] in "KMBT":
        mult = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[s[-1]]
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return None


def fetch_window(date_from: str, date_to: str, importance: int,
                 tries: int = 5) -> list:
    body = urllib.parse.urlencode({
        "country[]": COUNTRY_US, "importance[]": importance,
        "dateFrom": date_from, "dateTo": date_to,
        "timeZone": 0, "timeFilter": "timeRemain",
        "currentTab": "custom", "limit_from": 0,
    }).encode()
    # 429 is routine here, not exceptional: back off and keep going rather
    # than losing the window.
    raw = None
    for attempt in range(tries):
        try:
            raw = urllib.request.urlopen(
                urllib.request.Request(URL, data=body, headers=HEADERS),
                timeout=40).read().decode("utf-8", "ignore")
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == tries - 1:
                raise
            wait = 20 * (attempt + 1)
            print(f"    429, backing off {wait}s", flush=True)
            time.sleep(wait)
    if raw is None:
        return []
    payload = json.loads(raw).get("data", "")

    out, day = [], None
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", payload, re.S):
        # Day separator rows carry the date the following rows belong to.
        d = _text(tr, r'class="[^"]*theDay[^"]*"[^>]*>(.*?)</td>')
        if d:
            day = d
        actual = _text(tr, r'id="eventActual_\d+"[^>]*>(.*?)</td>')
        if not actual:
            continue            # no print yet, or a speech - nothing to measure
        name = _text(tr, r'class="[^"]*event[^"]*"[^>]*>(.*?)</td>')
        forecast = _text(tr, r'id="eventForecast_\d+"[^>]*>(.*?)</td>')
        previous = _text(tr, r'id="eventPrevious_\d+"[^>]*>(.*?)</td>')
        tm = _text(tr, r'class="[^"]*time[^"]*"[^>]*>(.*?)</td>')
        out.append({
            "at": _stamp(day, tm),
            "day": day,
            "time": tm,
            "event": name,
            "actual_raw": actual, "forecast_raw": forecast,
            "previous_raw": previous,
            "actual": _num(actual), "forecast": _num(forecast),
            "previous": _num(previous),
            "importance": importance,
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", required=True)
    ap.add_argument("--to", dest="end", required=True)
    ap.add_argument("--importance", type=int, default=3, help="3=high, 2=med")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    import os
    rows = []
    if os.path.exists(a.out):
        rows = json.load(open(a.out))
        print(f"resuming with {len(rows):,} releases already fetched")
    have = {(r.get("at"), r.get("event")) for r in rows}

    start = datetime.date.fromisoformat(a.start)
    end = datetime.date.fromisoformat(a.end)
    cur = start
    while cur <= end:
        stop = min(cur + datetime.timedelta(days=WINDOW_DAYS - 1), end)
        try:
            got = fetch_window(cur.isoformat(), stop.isoformat(), a.importance)
            got = [g for g in got if (g.get("at"), g.get("event")) not in have]
            have.update((g.get("at"), g.get("event")) for g in got)
            rows += got
            print(f"  {cur} -> {stop}: {len(got):3d} releases", flush=True)
        except Exception as e:
            print(f"  {cur} -> {stop}: FAILED {type(e).__name__}: {str(e)[:70]}",
                  flush=True)
        cur = stop + datetime.timedelta(days=1)
        time.sleep(PAUSE)

    with_surprise = [r for r in rows
                     if r["actual"] is not None and r["forecast"] is not None]
    json.dump(rows, open(a.out, "w"), indent=1)
    print(f"\n{len(rows):,} releases with an actual, "
          f"{len(with_surprise):,} of them also forecast -> {a.out}")


if __name__ == "__main__":
    main()
