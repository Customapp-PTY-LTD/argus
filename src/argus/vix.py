"""VIX / VXN regime: is the volatility index calm or not, by its own history.

The rule comes from an external "Index 15-Minute Bands" tool reviewed on
2026-11-08. A setup there counts as "calm" when the latest 15m VIX close is
at or below the median of the 15m VIX closes the tool had stored. We copy the
rule but bound it: the median is taken over the trailing TRAILING_SESSIONS
regular NY sessions (SESSION_BARS 15m bars each), not the whole store, so the
yardstick moves with the market instead of freezing at the first day of data.

What this is and is not: "calm" is a comparison of one number against the
median of the recent past of the same number - a historical frequency. It is
not a forecast, it says nothing about where the index goes next, and no edge
is claimed for trading only when it is calm. It exists so the critic can
record the regime on every trade attempt and the band-fade signal source can
stand aside when the regime is not calm; whether either helps is for the
backtest and the live record to say.

The series live in `market_candles` under their own symbols (^VIX, ^VXN),
never mixed with broker candles, the same way fetch_index_history.py stores
^GSPC / ^NDX / ^DJI. Yahoo serves 15m only about 60 days back, so
scripts/fetch_index_intraday.py backfills once and `refresh` keeps the tail
current.
"""

import datetime
import json
import statistics
import urllib.parse
import urllib.request

# broker CFD -> the volatility index that goes with it. The Dow has no
# volatility index of its own here; VIX (S&P 500) is the nearest read.
INDEX_FOR = {"US500m": "^VIX", "USTECm": "^VXN", "US30m": "^VIX"}
TIMEFRAME = "15m"
SESSION_BARS = 26          # 15m bars in one regular NY session (6.5 hours)
TRAILING_SESSIONS = 60
MIN_ROWS = 200             # under this the median is not worth quoting
CHUNK = 500
UA = {"User-Agent": "Mozilla/5.0 (argus research)"}
CHART_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
             "?interval={interval}&range={range}")


def shape_rows(symbol: str, timeframe: str, payload: dict) -> list:
    """Yahoo chart JSON -> market_candles rows. Pure: no network, no clock."""
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return []
    result = results[0]
    stamps = result.get("timestamp") or []
    q = result["indicators"]["quote"][0]
    volume = q.get("volume") or [None] * len(stamps)
    rows = []
    for i, ts in enumerate(stamps):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        # Yahoo leaves holidays and halts as nulls; a bar without a close
        # is not a bar.
        if None in (o, h, l, c):
            continue
        rows.append({
            "symbol": symbol, "timeframe": timeframe,
            "time": datetime.datetime.fromtimestamp(
                ts, datetime.timezone.utc).isoformat(),
            "open": o, "high": h, "low": l, "close": c,
            "tick_volume": volume[i],
        })
    return rows


def fetch_bars(symbol: str, interval: str, range_: str) -> list:
    """One Yahoo chart request, shaped. Network errors propagate."""
    req = urllib.request.Request(
        CHART_URL.format(sym=urllib.parse.quote(symbol),
                         interval=interval, range=range_), headers=UA)
    payload = json.load(urllib.request.urlopen(req, timeout=60))
    return shape_rows(symbol, interval, payload)


def refresh(supabase) -> int:
    """Pull the last 5 days of 15m ^VIX and ^VXN and upsert them. Returns
    the number of rows written. merge=True because the newest bar of a pull
    can still be forming: skipping duplicates would freeze its first close.
    Exceptions propagate - the runner catches and logs them."""
    total = 0
    for sym in ("^VIX", "^VXN"):
        rows = fetch_bars(sym, TIMEFRAME, "5d")
        for i in range(0, len(rows), CHUNK):
            supabase.insert("market_candles", rows[i:i + CHUNK],
                            on_conflict="symbol,timeframe,time", merge=True)
        total += len(rows)
    return total


def regime(supabase, instrument: str):
    """The volatility regime behind `instrument`, or None when unknown.

    None means "cannot say" (no mapped index, or under MIN_ROWS of history),
    never "calm". `calm` is last close <= the median of every close read."""
    sym = INDEX_FOR.get(instrument)
    if sym is None:
        return None
    rows = supabase.select_all(
        "market_candles", {"symbol": sym, "timeframe": TIMEFRAME},
        "time,close", order="time.desc",
        limit=SESSION_BARS * TRAILING_SESSIONS) or []
    rows = [r for r in rows if r.get("close") is not None]
    if len(rows) < MIN_ROWS:
        return None
    closes = [float(r["close"]) for r in rows]
    last, median = closes[0], statistics.median(closes)
    return {"symbol": sym, "last": last, "last_at": str(rows[0]["time"]),
            "median": median, "calm": last <= median, "n": len(closes)}
