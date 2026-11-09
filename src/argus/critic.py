"""The critic: a second opinion that has no trading authority.

Layer 1 (this module) is deliberately NOT intelligent. Every check here is
a fact about a proposed trade or about the record behind it, checkable in
microseconds, and each one exists because the live record shows it going
wrong:

  inverted_rr        2026-09-09: stop 27pts, target 18pts. Risking 1.5x
                     what you're trying to make needs a 60% hit rate just
                     to break even, and it's a static config fact.
  rr_band            2026-10-28 (user): the target must sit between 2x and
                     5x the stop. The live geometry had been a flat 1.5x.
  stop_inside_noise  the same day the Dow ranged 380 points and fell 266;
                     a 27-point stop is 7% of that range, so a correct
                     short was stopped by an ordinary pullback. 7 of 9
                     losses exited exactly at the stop.
  one_way_book       560 shorts to 26 longs, all time. That is not a market
                     read, it is a structural bias - and nobody noticed for
                     a month.
  risk_vs_equity     lot_multiplier 10x survived the account going from
                     $100k paper to R10k.
  trades_per_day     2026-09-08 ran 66 trades at negative expectancy.
  expectancy_drift   the record turning negative should slow the bot down
                     on its own, not wait to be spotted.
  one_way_book and expectancy_drift were promoted to BLOCK on 2026-09-15
  and returned to WARN on 2026-09-16 at the operator's direction: as
  blocks they refused every entry, and the decision to trade is his.
  one_way_book was a BLOCK again by 2026-11-05, when the operator asked to
  trade a one-direction sell-off and every signal was a short: it is WARN
  again from that day, still logged on every attempt but no longer
  refusing. expectancy_drift has stayed WARN throughout.

  stale_brain        brain_state sat frozen at 2026-08-13 for a month while
                     the pilot kept trading its score of -0.71. The worst
                     bug in this project, and invisible until something
                     checked the timestamp.
  vix_regime         2026-11-08: records whether the VIX/VXN is above its
                     trailing median (vix.py). WARN or INFO only, never a
                     BLOCK: a historical frequency, not a forecast.

A 'block' finding refuses the trade. A 'warn' finding lets it through and
writes the row anyway, so the pattern is visible before it costs money.
Layer 2 - the judgement review that reads the whole day and asks why -
lives in critic_review.py and can only raise flags this layer enforces.
"""

import datetime
import statistics

from . import vix

BLOCK, WARN, INFO = "block", "warn", "info"

# A book this lopsided over this many recent trades is a bias, not a view.
# Tightened 2026-09-28 (user): September ran 141 short to 5 long, then the
# throttled era ran 5 long to 1 short — it does not mix, it flips wholesale.
# At ~10 trades/day a 20-trade window is about two sessions, so this flags
# a direction that has owned two days running. It flags only the
# OVER-REPRESENTED side.
# Severity is WARN since 2026-11-05 (user): in a one-direction sell-off every
# signal is a short, so as a BLOCK it refused all of them while the opposite
# direction never signalled - it throttled the bot to a standstill. The
# finding is still written to `reviews` on every attempt. The known cost:
# on 2026-09-11 the same short-only signal lost R360 when the market turned
# (control/reports/deep-review-20260914145432.md).
ONE_WAY_WINDOW = 20
ONE_WAY_RATIO = 0.80
ONE_WAY_SEVERITY = WARN
# Expectancy is judged over the last N closed trades, and only once there
# are enough of them to mean anything.
EXPECTANCY_WINDOW = 30
EXPECTANCY_MIN_N = 15
# Reward:risk band (user, 2026-10-28): the target is never nearer than 2x
# the stop nor farther than 5x. pilot.target_ratio picks the number inside
# it; this is the check that no trade leaves outside it. The tolerance
# absorbs the broker-digit rounding of the two prices (1.9996 is 2).
RR_MIN = 2.0
RR_MAX = 5.0
RR_TOLERANCE = 0.01


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def horizon_minutes(supabase, default: int = 60) -> int:
    """The horizon a pilot trade is judged over — the scale its stop has to
    survive."""
    try:
        row = supabase.select_one("brain_settings", {"id": 1}) or {}
        return int(row.get("horizon_minutes") or default)
    except Exception:
        return default


def noise_scale(supabase, symbol: str, minutes: int, windows: int = 36):
    """MEDIAN price range over `minutes`-long windows — the distance the
    instrument routinely travels inside one holding period.

    Not the 1-minute ATR. Measuring a 60-minute trade's stop against a
    1-minute ATR is the mistake that hid this problem: on 2026-09-09 the
    Dow's 1m ATR was 10 pts, which made a 27-point stop look like a
    comfortable 2.7x — while the MEDIAN 60-minute range was 52.9 pts, so
    the stop was half a typical hour and was duly hit by an ordinary
    pullback in a day the index fell 266 points.

    None when there isn't enough history — the caller must treat that as
    "unknown", never as "fine"."""
    # select_all, not select: a 720m window needs 25,920 one-minute rows
    # and PostgREST hands back 1000. With select() this returned None for
    # every horizon past ~1h, which silently downgraded the check from
    # BLOCK to a "not enough history" WARN — the exact failure mode that
    # froze the brain, reproduced inside the thing built to catch it.
    rows = supabase.select_all(
        "market_candles", {"symbol": symbol, "timeframe": "1m"},
        "time,high,low", order="time.desc",
        limit=minutes * windows) or []
    if len(rows) < minutes * 3:
        return None
    # Bucket by WALL-CLOCK time, not row count. The candle history has
    # gaps (weekends, outages, the ten days the broker was down), so 60
    # consecutive rows can span half a day and inflate the range — which
    # is exactly what it did: 106 pts instead of the true 53.
    buckets = {}
    span = minutes * 60
    for r in rows:
        try:
            t = datetime.datetime.fromisoformat(
                str(r["time"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        key = int(t.timestamp()) // span
        hi, lo = float(r["high"]), float(r["low"])
        cur = buckets.get(key)
        if cur is None:
            buckets[key] = [hi, lo, 1]
        else:
            cur[0] = max(cur[0], hi)
            cur[1] = min(cur[1], lo)
            cur[2] += 1
    # Only windows with enough coverage to describe a real range.
    ranges = [hi - lo for hi, lo, n in buckets.values() if n >= minutes * 0.6]
    if len(ranges) < 3:
        return None
    return statistics.median(ranges)


class Finding:
    __slots__ = ("check", "severity", "finding", "evidence")

    def __init__(self, check, severity, finding, evidence=None):
        self.check, self.severity = check, severity
        self.finding, self.evidence = finding, evidence or {}

    @property
    def blocking(self) -> bool:
        return self.severity == BLOCK


def _inverted_rr(price, stop_loss, take_profit):
    risk = abs(price - stop_loss)
    reward = abs(take_profit - price)
    if not risk or not reward:
        return None
    if risk >= reward:
        return Finding(
            "inverted_rr", BLOCK,
            f"stop is {risk:.1f} pts but target is only {reward:.1f} pts — "
            f"risking {risk / reward:.2f}x the reward needs a "
            f"{risk / (risk + reward):.0%} hit rate just to break even",
            {"risk_pts": round(risk, 2), "reward_pts": round(reward, 2),
             "ratio": round(risk / reward, 3)})
    return None


def _rr_band(price, stop_loss, take_profit):
    risk = abs(price - stop_loss)
    reward = abs(take_profit - price)
    if not risk or not reward or risk >= reward:
        return None   # inverted_rr already speaks for these
    ratio = reward / risk
    if ratio < RR_MIN - RR_TOLERANCE or ratio > RR_MAX + RR_TOLERANCE:
        return Finding(
            "rr_band", BLOCK,
            f"target is {ratio:.2f}x the stop ({reward:.1f} pts against "
            f"{risk:.1f}) - the allowed band is {RR_MIN:g}x to {RR_MAX:g}x",
            {"risk_pts": round(risk, 2), "reward_pts": round(reward, 2),
             "ratio": round(ratio, 3), "min": RR_MIN, "max": RR_MAX})
    return None


def _stop_inside_noise(supabase, symbol, price, stop_loss, min_mult):
    if not min_mult:
        return None
    mins = horizon_minutes(supabase)
    scale = noise_scale(supabase, symbol, mins)
    if scale is None:
        return Finding("stop_inside_noise", WARN,
                       f"not enough {symbol} candle history to size the stop "
                       f"against a {mins}m holding period — flying blind "
                       f"on geometry")
    risk = abs(price - stop_loss)
    if risk < scale * min_mult:
        return Finding(
            "stop_inside_noise", BLOCK,
            f"stop is {risk:.1f} pts but {symbol} routinely travels "
            f"{scale:.1f} pts inside a {mins}m window — the stop is only "
            f"{risk / scale:.2f}x that (floor {min_mult:.2f}x), so a correct "
            f"call gets stopped by an ordinary pullback",
            {"risk_pts": round(risk, 2), "horizon_minutes": mins,
             "median_range": round(scale, 2),
             "multiple": round(risk / scale, 3)})
    return None


# A brain older than this is a fossil, not an opinion.
STALE_BRAIN_MINUTES = 90


def _stale_brain(supabase, symbol):
    """The check that would have caught the worst bug in this project.

    2026-09-09: brain_state for US30m was frozen at 2026-08-13 with score
    -0.71. maybe_emit() returns None BEFORE writing brain_state when there
    are too few bars, and the analyzer reads 1h candles while the collector
    only ever stores 1m - so the higher timeframes died on 2026-08-13 and
    the brain stopped updating silently. Every trade for the next month was
    fired off that one fossil score by the standing-conviction pass, which
    is why 94 of 94 trades were short and all 45 US30m entries carried a
    byte-identical reason string. An opinion with a timestamp is checkable;
    nobody checked it."""
    row = supabase.select_one("brain_state", {"symbol": symbol}) or {}
    at = row.get("at")
    if not at:
        return Finding("stale_brain", BLOCK,
                       f"no brain_state for {symbol} at all — there is no "
                       f"live opinion to trade on")
    try:
        seen = datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return Finding("stale_brain", BLOCK,
                       f"brain_state for {symbol} has an unreadable "
                       f"timestamp ({at!r})")
    age_min = ((datetime.datetime.now(datetime.timezone.utc) - seen)
               .total_seconds() / 60)
    if age_min > STALE_BRAIN_MINUTES:
        return Finding(
            "stale_brain", BLOCK,
            f"brain_state for {symbol} is {age_min / 60 / 24:.1f} DAYS old "
            f"(written {seen:%Y-%m-%d %H:%M} UTC, score "
            f"{row.get('score')}) — the analyzer has stopped publishing "
            f"opinions and this trade would be fired off a fossil",
            {"age_minutes": round(age_min, 1), "brain_at": str(at),
             "score": row.get("score")})
    return None


def _one_way_book(supabase, side):
    rows = supabase.select("trades", {"origin": "bot"}, "side",
                           order="opened_at.desc", limit=ONE_WAY_WINDOW) or []
    if len(rows) < ONE_WAY_WINDOW:
        return None
    same = sum(1 for r in rows if r.get("side") == side)
    ratio = same / len(rows)
    if ratio >= ONE_WAY_RATIO:
        return Finding(
            "one_way_book", ONE_WAY_SEVERITY,
            f"{same} of the last {len(rows)} trades were also {side} "
            f"({ratio:.0%}) — this is a one-way book, so the record measures "
            f"the trend as much as the strategy",
            {"same_side": same, "window": len(rows), "ratio": round(ratio, 3)})
    return None


def _vix_regime(supabase, symbol):
    """Records the volatility regime on every attempt. Never blocks: the
    critic states facts, and "calm" is only the latest 15m close against the
    trailing median of the same index - a historical frequency, no edge."""
    try:
        r = vix.regime(supabase, symbol)
    except Exception:
        r = None
    if r is None:
        return Finding("vix_regime", INFO,
                       f"VIX regime unknown for {symbol} "
                       f"(no 15m VIX history yet)", {})
    evidence = {"symbol": r["symbol"], "last": r["last"],
                "median": r["median"], "calm": r["calm"], "n": r["n"]}
    window = f"{vix.TRAILING_SESSIONS}-session median"
    if r["calm"]:
        return Finding(
            "vix_regime", INFO,
            f"{r['symbol']} {r['last']:.1f} at or below its {window} "
            f"{r['median']:.1f}: calm regime", evidence)
    return Finding(
        "vix_regime", WARN,
        f"{r['symbol']} {r['last']:.1f} above its {window} "
        f"{r['median']:.1f}: the fade rule's own gate would stand aside",
        evidence)


def _risk_vs_equity(price, stop_loss, lots, contract_size, equity, max_pct):
    if not (equity and max_pct and contract_size):
        return None
    risk_money = abs(price - stop_loss) * lots * contract_size
    pct = risk_money / equity * 100
    if pct > max_pct:
        return Finding(
            "risk_vs_equity", BLOCK,
            f"this trade risks {risk_money:,.0f} to its stop — {pct:.1f}% of "
            f"{equity:,.0f} equity, over the {max_pct:.1f}% ceiling",
            {"risk_money": round(risk_money, 2), "pct_of_equity": round(pct, 2),
             "equity": round(equity, 2)})
    return None


def _trades_per_day(supabase, cap):
    if not cap:
        return None
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    rows = supabase.select("trades",
                           {"origin": "bot", "opened_at": f"gte.{today}"},
                           "ref", limit=cap + 1) or []
    if len(rows) >= cap:
        return Finding(
            "trades_per_day", BLOCK,
            f"{len(rows)} trades already opened today, cap is {cap} — "
            f"frequency is how a small edge becomes a big loss",
            {"opened_today": len(rows), "cap": cap})
    return None


def _expectancy_drift(supabase):
    rows = supabase.select("trades", {"origin": "bot", "closed_at": "not.is.null"},
                           "pnl", order="closed_at.desc",
                           limit=EXPECTANCY_WINDOW) or []
    pnls = [float(r["pnl"]) for r in rows if r.get("pnl") is not None]
    if len(pnls) < EXPECTANCY_MIN_N:
        return None
    avg = statistics.fmean(pnls)
    if avg < 0:
        wins = sum(1 for p in pnls if p > 0)
        return Finding(
            "expectancy_drift", WARN,
            f"the last {len(pnls)} closed trades average {avg:+.2f} "
            f"({wins}W/{len(pnls) - wins}L) — the edge is negative right now",
            {"n": len(pnls), "avg_pnl": round(avg, 2), "wins": wins})
    return None


def review_trade(supabase, rules: dict, *, symbol: str, side: str, price: float,
                 stop_loss: float, take_profit: float, lots: float,
                 contract_size: float | None, equity: float | None,
                 signal_id=None) -> list:
    """Every Layer 1 check against one proposed trade. Returns findings,
    worst first; the caller refuses the trade if any is blocking."""
    if not rules.get("critic_enabled", True):
        return []
    checks = [
        _stale_brain(supabase, symbol),
        _inverted_rr(price, stop_loss, take_profit),
        _rr_band(price, stop_loss, take_profit),
        _stop_inside_noise(supabase, symbol, price, stop_loss,
                           float(rules.get("critic_min_stop_atr") or 0)),
        _risk_vs_equity(price, stop_loss, lots, contract_size, equity,
                        float(rules.get("critic_max_risk_pct") or 0)),
        _trades_per_day(supabase, int(rules.get("max_trades_per_day") or 0)),
        _one_way_book(supabase, side),
        _vix_regime(supabase, symbol),
        _expectancy_drift(supabase),
    ]
    findings = [f for f in checks if f is not None]
    order = {BLOCK: 0, WARN: 1, INFO: 2}
    findings.sort(key=lambda f: order[f.severity])
    for f in findings:
        supabase.insert("reviews", {
            "layer": "pretrade", "severity": f.severity,
            "check_name": f.check, "instrument": symbol,
            "finding": f.finding, "evidence": f.evidence,
            "signal_id": signal_id,
        })
    return findings
