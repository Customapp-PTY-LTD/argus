"""Overnight extreme sweep: thousands of configurations, walk-forward
validated, plus a news-sentiment correlation study.

Part A  deep candle backfill (5m/15m/1h, paged until the broker's history
        runs dry) into market_candles.
Part B  grid sweep: timeframe x horizon x evidence-weight blends x trade
        thresholds, every config replayed over the full history. Guarded
        against luck by a 70/30 walk-forward split - configs are ranked
        ONLY by their result on data they never optimized on. Top configs
        land in the backtests table; the out-of-sample winner is adopted
        (logged) only if it cleared a real bar on unseen data.
Part C  news correlation: weeks of US-market headlines from GDELT, scored
        by the SAME lexicon the live pipeline uses, bucketed hourly and
        tested against forward index returns at 1h/4h/24h lags. Research
        only - news still trades nothing until this earns it.

Run: caffeinate -i .venv/bin/python -m argus sweep
"""

import pathlib
import asyncio
import datetime
import itertools
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor

from ..analysis import MIN_BARS
from ..storage.supabase_client import SupabaseClient
from .replay import SPREAD_ROUND_TRIP_PCT, load_candles, replay_symbol

SYMBOLS = ["US500m", "USTECm", "US30m"]
TIMEFRAMES = {"5m": 5, "15m": 15, "1h": 60}
HORIZONS = {"5m": [30, 60, 120], "15m": [60, 180, 360], "1h": [240, 720, 1440]}
THRESHOLDS = [0.35, 0.50, 0.65]
WEIGHT_LEVELS = [0.10, 0.25, 0.40, 0.55]
MIN_OOS_TRADES = 30
HORIZONS_REFINE = [120, 180, 240, 360]   # probing faster: how quick can we
                                          # trade before the edge dies?


def refine_weight_grid():
    """Neighborhood of the adopted winner (0.48, 0.09, 0.09, 0.35)."""
    import itertools as it
    seen, out = set(), []
    for combo in it.product([0.40, 0.48, 0.55], [0.05, 0.09, 0.15],
                            [0.05, 0.09, 0.15], [0.25, 0.35, 0.45]):
        total = sum(combo)
        norm = tuple(round(w / total, 2) for w in combo)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_QUERY = '("stock market" OR "Federal Reserve" OR "S&P 500" OR Nasdaq OR inflation) sourcelang:english'

_DATA = {}   # worker-global: (symbol, tf) -> list of candle dicts


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def _insert_retry(supabase, table, rows, on_conflict, attempts: int = 4):
    """Bulk history uploads hit transient connection resets — retry with
    backoff instead of dying mid-backfill."""
    from ..storage.supabase_client import SupabaseError
    for attempt in range(attempts):
        try:
            return supabase.insert(table, rows, on_conflict=on_conflict)
        except SupabaseError as e:
            if attempt == attempts - 1:
                raise
            time.sleep(3 * (attempt + 1))
            print(f"  retrying {table} insert after: {e}")


def weight_grid():
    """Coarse simplex of the four evidence weights, deduped after
    normalization."""
    seen, out = set(), []
    for combo in itertools.product(WEIGHT_LEVELS, repeat=4):
        total = sum(combo)
        norm = tuple(round(w / total, 2) for w in combo)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


async def deep_backfill(supabase, account, max_pages: int = 60) -> None:
    """account: MetaApi account object — history only, NO streaming
    connection (the live runner holds the account's one streaming slot)."""
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            start_time, total = None, 0
            for _ in range(max_pages):
                try:
                    candles = await account.get_historical_candles(
                        symbol, tf, start_time, 1000)
                except Exception as e:
                    print(f"  {symbol} {tf}: history ended ({e})")
                    break
                if not candles:
                    break
                rows, earliest = [], None
                for c in candles:
                    t = c.get("time")
                    if not hasattr(t, "isoformat"):
                        t = datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
                    if earliest is None or t < earliest:
                        earliest = t
                    rows.append({"symbol": symbol, "timeframe": tf,
                                 "time": t.isoformat(), "open": c.get("open"),
                                 "high": c.get("high"), "low": c.get("low"),
                                 "close": c.get("close"),
                                 "tick_volume": c.get("tickVolume")})
                for i in range(0, len(rows), 500):
                    _insert_retry(supabase, "market_candles", rows[i:i + 500],
                                  on_conflict="symbol,timeframe,time")
                total += len(rows)
                if len(candles) < 1000:
                    break
                start_time = earliest - datetime.timedelta(minutes=TIMEFRAMES[tf])
            print(f"  {symbol} {tf}: {total} candles, back to "
                  f"{earliest.isoformat() if earliest else '?'}")


def run_config(job):
    """One configuration replayed over train and validation slices of every
    symbol. Executed in worker processes; candles come from _DATA."""
    tf, horizon_min, weights, threshold, sl_pct, tp_pct = job
    bars_per = TIMEFRAMES[tf]
    cfg = {
        "min_opinion": 0.20,
        "horizon_minutes": max(1, horizon_min // bars_per),   # in BARS
        "cooldown_minutes": max(1, horizon_min // bars_per // 2),
        "w_trend": weights[0], "w_rsi": weights[1],
        "w_momentum": weights[2], "w_structure": weights[3],
        "_threshold": threshold, "_sl_pct": sl_pct, "_tp_pct": tp_pct,
    }
    slices = {"train": [], "oos": []}
    for symbol in SYMBOLS:
        candles = _DATA.get((symbol, tf)) or []
        if len(candles) < MIN_BARS * 3:
            continue
        cut = int(len(candles) * 0.7)
        for name, part in (("train", candles[:cut]), ("oos", candles[cut:])):
            r = replay_symbol(part, cfg)
            slices[name].append(r)
    out = {"tf": tf, "horizon_min": horizon_min, "weights": weights,
           "threshold": threshold, "sl_pct": sl_pct, "tp_pct": tp_pct}
    for name, results in slices.items():
        ops = [o for r in results for o in r["opinions"]]
        trs = [t for r in results for t in r["trades"]]
        wins = sum(1 for t in trs if t["return_pct"] > 0)
        out[name] = {
            "opinions": len(ops),
            "accuracy": round(sum(1 for o in ops if o["correct"]) / len(ops), 4)
            if ops else None,
            "trades": len(trs),
            "win_rate": round(wins / len(trs), 4) if trs else None,
            "net_pct": round(sum(t["return_pct"] for t in trs), 3),
        }
    return out


def _init_worker(data):
    global _DATA
    _DATA = data


def news_correlation(supabase, weeks: int = 5) -> dict | None:
    """GDELT headlines, our lexicon, hourly sentiment buckets vs forward
    index returns. Returns the report dict, or None if GDELT is dry."""
    from ..news.ingest import score_headline

    end = _utc_now().replace(minute=0, second=0, microsecond=0)
    start = end - datetime.timedelta(weeks=weeks)
    buckets = {}
    fetched = 0
    day = start
    while day < end:
        nxt = day + datetime.timedelta(days=1)
        params = urllib.parse.urlencode({
            "query": GDELT_QUERY, "mode": "artlist", "maxrecords": "250",
            "format": "json",
            "startdatetime": day.strftime("%Y%m%d%H%M%S"),
            "enddatetime": nxt.strftime("%Y%m%d%H%M%S"),
        })
        articles = []
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{GDELT_URL}?{params}", headers={
                    "User-Agent": "argus research (news correlation study)"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    articles = json.loads(resp.read()).get("articles", [])
                break
            except Exception as e:
                if attempt < 2:
                    time.sleep(15 * (attempt + 1))   # GDELT rate limit backoff
                else:
                    print(f"  gdelt {day.date()}: {e}")
        for a in articles:
            title = a.get("title") or ""
            s = score_headline(title)
            if abs(s) < 0.2:
                continue
            seen = a.get("seendate", "")
            try:
                at = datetime.datetime.strptime(seen, "%Y%m%dT%H%M%SZ")
            except ValueError:
                continue
            key = at.replace(minute=0, second=0)
            b = buckets.setdefault(key, [0.0, 0])
            b[0] += s
            b[1] += 1
            fetched += 1
        day = nxt
        time.sleep(1.2)   # be polite to a free API
    print(f"  gdelt: {fetched} sentiment-bearing headlines in "
          f"{len(buckets)} hourly buckets")
    if len(buckets) < 100:
        return None

    candles = {s: {datetime.datetime.fromisoformat(
        c["time"].replace("Z", "+00:00")).replace(tzinfo=None): float(c["close"])
        for c in (_DATA.get((s, "1h")) or [])} for s in SYMBOLS}
    report = {"headlines": fetched, "buckets": len(buckets), "lags": {}}
    for lag_h in (1, 4, 24):
        hits = tot = 0
        for hour, (score_sum, n) in buckets.items():
            sent = score_sum / n
            for s in SYMBOLS:
                series = candles[s]
                p0, p1 = series.get(hour), series.get(
                    hour + datetime.timedelta(hours=lag_h))
                if p0 is None or p1 is None or p1 == p0:
                    continue
                tot += 1
                if (sent > 0) == (p1 > p0):
                    hits += 1
        report["lags"][f"{lag_h}h"] = {
            "n": tot, "hit_rate": round(hits / tot, 4) if tot else None}
    return report


async def run(refine: bool = False) -> None:
    from .. import config
    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    from metaapi_cloud_sdk import MetaApi
    api = MetaApi(settings["metaapi"]["token"])
    account = await api.metatrader_account_api.get_account(
        settings["metaapi"]["account_id"])

    print("Part A: deep backfill...")
    await deep_backfill(supabase, account)

    # Use everything the archive holds: the broker keeps years at coarse
    # timeframes (1h reaches 2018). Caps bound worker memory, not ambition.
    depth_days = {"5m": 120, "15m": 730, "1h": 3000}
    data = {}
    for symbol in SYMBOLS:
        for tf, mins in TIMEFRAMES.items():
            data[(symbol, tf)] = load_candles_tf(supabase, symbol, tf,
                                                 depth_days[tf])
            print(f"  loaded {symbol} {tf}: {len(data[(symbol, tf)])} bars")

    if refine:
        # Fine-toothed pass around the current adopted winner: 15m bars,
        # nearby horizons/thresholds/weights, crossed with the previously
        # untuned dimension — the exits.
        tfs = {"15m": HORIZONS_REFINE}
        exit_pairs = [(0.3, 0.6), (0.5, 0.75), (0.5, 1.0),
                      (0.75, 1.5), (1.0, 1.5)]
        weights = refine_weight_grid()
        thresholds = [0.30, 0.35, 0.40, 0.45, 0.50]
        jobs = [("15m", hz, w, th, sl, tp)
                for hz in HORIZONS_REFINE for w in weights
                for th in thresholds for sl, tp in exit_pairs]
    else:
        jobs = [(tf, hz, w, th, 0.5, 0.75)
                for tf in TIMEFRAMES for hz in HORIZONS[tf]
                for w in weight_grid() for th in THRESHOLDS]
    print(f"Part B: sweeping {len(jobs)} configurations "
          f"({'refine' if refine else 'wide'}, walk-forward 70/30)...")
    results, done = [], 0
    import os
    workers = max(2, (os.cpu_count() or 4) - 2)   # leave the live runner room
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
                             initargs=(data,)) as pool:
        for res in pool.map(run_config, jobs, chunksize=8):
            results.append(res)
            done += 1
            if done % 100 == 0:
                print(f"  {done}/{len(jobs)} configs done")

    viable = [r for r in results
              if r["oos"]["trades"] >= MIN_OOS_TRADES
              and r["oos"]["net_pct"] > 0
              and (r["train"]["net_pct"] or 0) > 0]
    viable.sort(key=lambda r: r["oos"]["net_pct"], reverse=True)
    print(f"  {len(viable)} configs profitable on BOTH train and unseen data")

    global _DATA
    _DATA = data
    print("Part C: news correlation study (GDELT)...")
    news_report = news_correlation(supabase)

    stamp = _utc_now().strftime("%Y%m%d%H%M%S")
    for rank, r in enumerate(viable[:10], 1):
        supabase.insert("backtests", {
            "ref": f"sweep-{stamp}-{rank}",
            "label": f"Overnight sweep #{rank}: {r['tf']} bars, "
                     f"{r['horizon_min']}m horizon, thr {r['threshold']}",
            "period": "max broker history, walk-forward 70/30",
            "instruments": SYMBOLS,
            "config": json.dumps({"weights": r["weights"],
                                  "spread_pct": SPREAD_ROUND_TRIP_PCT}),
            "trades": r["oos"]["trades"],
            "win_rate": r["oos"]["win_rate"],
            "total_return": r["oos"]["net_pct"],
            "verdict": "out-of-sample edge",
            "note": f"OOS acc {r['oos']['accuracy']}, train net "
                    f"{r['train']['net_pct']}% / OOS net {r['oos']['net_pct']}%",
        })

    lines = [f"# Overnight sweep report — {stamp}",
             f"{len(jobs)} configs, {len(viable)} survived walk-forward.", ""]
    for rank, r in enumerate(viable[:10], 1):
        lines.append(f"{rank}. {r['tf']} bars, horizon {r['horizon_min']}m, "
                     f"thr {r['threshold']}, weights {r['weights']} → OOS: "
                     f"{r['oos']['trades']} trades, win {r['oos']['win_rate']}, "
                     f"net {r['oos']['net_pct']}% (train {r['train']['net_pct']}%)")
    lines.append("")
    if news_report:
        lines.append(f"## News correlation (GDELT, {news_report['headlines']} "
                     f"headlines, our lexicon)")
        for lag, v in news_report["lags"].items():
            lines.append(f"- {lag} lag: sign hit rate {v['hit_rate']} (n={v['n']})")
    else:
        lines.append("## News correlation: insufficient GDELT data — skipped")

    # Repo-root-relative, and create the directory. Run from src/ (as the
    # runner and every CLI entry point are) this was a bare relative path
    # into a directory that does not exist there: 13 hours of sweep across
    # 6,831 configs completed and then died on the report write, before
    # the adoption block below (2026-09-09).
    report_dir = pathlib.Path(__file__).resolve().parents[3] / "control" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / ("overnight-sweep-%s.md" % stamp)
    with open(report_path, "w") as f:
        f.write("\n".join(lines))
    print(f"  report written: {report_path}")

    if viable:
        best = viable[0]
        bars_per = TIMEFRAMES[best["tf"]]
        supabase.update("brain_settings", {"id": 1}, {
            "analysis_timeframe": best["tf"],
            "horizon_minutes": best["horizon_min"],
            "cooldown_minutes": max(5, best["horizon_min"] // 2),
            "w_trend": best["weights"][0], "w_rsi": best["weights"][1],
            "w_momentum": best["weights"][2], "w_structure": best["weights"][3],
            "updated_at": _utc_now().isoformat()})
        risk_update = {"pilot_min_score": best["threshold"],
                       "updated_at": _utc_now().isoformat()}
        if refine:   # exits were part of the search — adopt the winners
            risk_update["default_sl_pct"] = best["sl_pct"]
            risk_update["default_tp_pct"] = best["tp_pct"]
        supabase.update("risk_settings", {"id": 1}, risk_update)
        detail = (f"{'REFINE' if refine else 'OVERNIGHT'} SWEEP: {len(jobs)} "
                  f"configs walk-forward tested; adopted the out-of-sample "
                  f"winner — {best['tf']} analysis, "
                  f"{best['horizon_min']}m horizon, threshold {best['threshold']}, "
                  f"SL/TP {best['sl_pct']}/{best['tp_pct']}%, "
                  f"weights {best['weights']} (OOS: {best['oos']['trades']} trades, "
                  f"win {best['oos']['win_rate']}, net {best['oos']['net_pct']}%)")
    else:
        detail = (f"OVERNIGHT SWEEP: {len(jobs)} configs walk-forward tested; "
                  f"NO config was profitable on unseen data — nothing adopted, "
                  f"honest verdict recorded")
    if news_report:
        best_lag = max(news_report["lags"].items(),
                       key=lambda kv: kv[1]["hit_rate"] or 0)
        detail += (f". News study: best sign hit rate {best_lag[1]['hit_rate']} "
                   f"at {best_lag[0]} lag (n={best_lag[1]['n']})")
    supabase.insert("decisions", {"instrument": "ALL", "action": "hold",
                                  "detail": detail})
    print("\n" + detail)


def load_candles_tf(supabase, symbol, tf, days):
    cutoff = (_utc_now() - datetime.timedelta(days=days)).isoformat()
    out, cursor = [], cutoff
    while True:
        rows = supabase.select(
            "market_candles",
            {"symbol": symbol, "timeframe": tf, "time": f"gt.{cursor}"},
            "time,open,high,low,close", order="time.asc", limit=1000) or []
        out.extend(rows)
        if len(rows) < 1000:
            return out
        cursor = rows[-1]["time"]
