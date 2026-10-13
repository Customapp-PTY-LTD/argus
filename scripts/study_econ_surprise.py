"""Do economic surprises predict US500? Measure before anything trades.

Pairs with fetch_econ_history.py. For each high-impact US release where we
have both the actual and the forecast, take the surprise (actual minus
forecast), then measure the index's forward return from the release time.

Signed by surprise direction: if a positive surprise is followed by a rise,
that counts positive. A mean meaningfully above the raw drift over the same
windows would be evidence. Anything else is a schedule, not a signal.

No trading authority, by design - this is the gate's "prove it on its own
record first" applied to the calendar.

Run:  .venv/bin/python scripts/study_econ_surprise.py \\
          --events control/reports/econ-history.json [--symbol US500m]
"""
import argparse, datetime, json, statistics, sys, time, urllib.request
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from argus import config  # noqa: E402

HORIZONS = [1, 2, 4]


def candles(url, key, symbol, lo, hi):
    H = {"apikey": key, "Authorization": f"Bearer {key}"}
    out, cur = [], lo
    while True:
        q = (f"{url}/rest/v1/market_candles?symbol=eq.{symbol}&timeframe=eq.1h"
             f"&time=gt.{cur}&time=lt.{hi}&select=time,close&order=time.asc&limit=1000")
        for i in range(4):
            try:
                p = json.load(urllib.request.urlopen(
                    urllib.request.Request(q, headers=H), timeout=90)); break
            except Exception:
                if i == 3: raise
                time.sleep(4)
        out += p
        if len(p) < 1000: return out
        cur = p[-1]["time"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True)
    ap.add_argument("--symbol", default="US500m")
    a = ap.parse_args()
    s = config.load()
    url = s["supabase"]["url"].rstrip("/"); key = s["supabase"]["service_role_key"]

    ev = [e for e in json.load(open(a.events))
          if e.get("at") and e.get("actual") is not None
          and e.get("forecast") is not None and e["actual"] != e["forecast"]]
    if not ev:
        sys.exit("no releases carry both an actual and a differing forecast")
    ats = sorted(e["at"] for e in ev)
    lo = (datetime.datetime.fromisoformat(ats[0]) - datetime.timedelta(days=2)).isoformat()
    hi = (datetime.datetime.fromisoformat(ats[-1]) + datetime.timedelta(days=2)).isoformat()
    bars = candles(url, key, a.symbol, lo, hi)
    print(f"{a.symbol}: {len(bars):,} 1h bars   releases with a surprise: {len(ev):,}")
    series = [(datetime.datetime.fromisoformat(b["time"].replace("Z", "+00:00")),
               float(b["close"])) for b in bars]
    if not series:
        sys.exit("no candles in that window - is the history loaded?")

    def close_at(ts):
        prev = None
        for t, c in series:
            if t <= ts: prev = (t, c)
            else: break
        return prev

    agg = defaultdict(lambda: defaultdict(list))
    per_event = defaultdict(list)
    matched = 0
    for e in ev:
        t0 = datetime.datetime.fromisoformat(e["at"])
        base = close_at(t0)
        if not base: continue
        sign = 1 if e["actual"] > e["forecast"] else -1
        hit = False
        for h in HORIZONS:
            nxt = close_at(t0 + datetime.timedelta(hours=h))
            if not nxt or nxt[0] <= base[0]: continue
            ret = (nxt[1] - base[1]) / base[1] * 100
            agg[h]["signed"].append(ret * sign)
            agg[h]["raw"].append(ret)
            if h == 2: per_event[e["event"].split("(")[0].strip()].append(ret * sign)
            hit = True
        matched += hit
    print(f"matched to candles: {matched:,}\n")
    print(f"{'horizon':>8s} {'n':>6s} {'mean signed %':>14s} {'hit rate':>9s} "
          f"{'mean raw %':>11s} {'+/-SE':>8s}")
    for h in HORIZONS:
        sg, raw = agg[h]["signed"], agg[h]["raw"]
        if not sg: continue
        se = statistics.pstdev(sg) / (len(sg) ** 0.5)
        hit = sum(1 for x in sg if x > 0) / len(sg) * 100
        print(f"{h:7d}h {len(sg):6d} {statistics.fmean(sg):+14.4f} {hit:8.1f}% "
              f"{statistics.fmean(raw):+11.4f} {se:8.4f}")
    print("\n  signed% > 0 and > 2 SE would be evidence. Otherwise: no signal.")
    print(f"\n  by release type (2h, n>=4):")
    for name, xs in sorted(per_event.items(), key=lambda kv: -statistics.fmean(kv[1])):
        if len(xs) < 4: continue
        print(f"    {name[:38]:38s} n={len(xs):3d}  {statistics.fmean(xs):+.4f}%")


if __name__ == "__main__":
    main()
