"""Paper pilot: the bot trades its own technical signals on the DEMO account.

This is a DELIBERATE override of the Stage 3 gate, chosen by the user and
logged on 2026-08-06 (control/decision-log.md). The record it produces is
honest forward-test data either way — every pilot trade carries the signal
reasoning that caused it.

Discipline still binds, in code:
  - pilot_enabled flag and kill switch (risk_settings) checked every time
  - only strong opinions trade: |score| >= pilot_min_score
  - instrument allow-list and max_open_positions guardrails
  - minimum volume only, broker-side SL/TP from the risk profile
  - one open pilot position per instrument
"""

import datetime
import math

from . import critic, money
from .critic import RR_MAX, RR_MIN
from .trading import derive_exits

# The playbook: refuse setups with a proven losing record.
# Raised 5 -> 12 on 2026-10-08. At 5, a live run could veto a far larger
# backtest on nothing: 'long|trend-up|breakout-above-resistance' was banned
# on 0W/5L while its backtest ran 52/135 (38.5%) and POSITIVE (+0.34%) - the
# only positive line in the table. At a true 38.5% rate, 0-for-5 comes up
# 8.8% of the time, so that ban was noise with a veto. Twelve is the point
# where a live record is saying something a 135-trade backtest is not. The
# bans resting on real evidence (short|trend-down|mid-range at 3W/10L over
# 13) are unaffected.
PLAYBOOK_MIN_TRADES = 12     # a setup earns a verdict only after this many
PLAYBOOK_MAX_WIN_RATE = 0.35  # below this (and net-negative) it's refused

# Scout tier (learn mode): signals below the money bar but above this
# still trade — at minimum size. Volume for the learning machine at
# tuition prices; full exposure stays reserved for validated conviction.
SCOUT_MIN_SCORE = 0.35

# Headroom over the critic's stop_inside_noise floor, so the widened stop
# clears it after broker-digit rounding and a little drift before the critic
# re-reads the range.
STOP_NOISE_MARGIN = 1.10


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def log_skip_once(supabase, instrument: str, detail: str, signal_id=None,
                  window_minutes: int = 120) -> None:
    """The standing-conviction retry re-attempts every 15 minutes; an
    unchanged verdict shouldn't flood the feed. One row per distinct
    verdict per window."""
    since = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(minutes=window_minutes)).isoformat()
    recent = supabase.select(
        "decisions",
        {"instrument": instrument, "action": "skip",
         "detail": f"eq.{detail}", "at": f"gte.{since}"},
        "id", limit=1) or []
    if recent:
        return
    row = {"instrument": instrument, "action": "skip", "detail": detail}
    if signal_id:
        row["signal_id"] = signal_id
    supabase.insert("decisions", row)


def target_ratio(score: float | None, floor: float) -> float:
    """Reward:risk for a trade at this conviction: RR_MIN at the weakest
    conviction that can trade (`floor`), RR_MAX at 1.0, linear between.
    Out-of-range or missing conviction clamps to the band, never outside it."""
    span = 1.0 - floor
    if score is None or span <= 0:
        return RR_MIN
    frac = min(1.0, max(0.0, (abs(score) - floor) / span))
    return round(RR_MIN + (RR_MAX - RR_MIN) * frac, 2)


def noise_floor_points(rules: dict, noise: float | None) -> float | None:
    """The narrowest stop the critic's stop_inside_noise check will admit
    (with STOP_NOISE_MARGIN headroom), in points, for this median range.
    A fixed per-instrument stop goes stale as volatility drifts - on
    2026-11-06 the range went 14 -> 24.5 pts and the 17 pt stop set the day
    before was under the floor within hours. None when the range is unknown
    (no history): the caller keeps the configured stop."""
    if noise is None or noise <= 0:
        return None
    return float(math.ceil(
        noise * float(rules.get("critic_min_stop_atr") or 0.75)
        * STOP_NOISE_MARGIN))


def exits_for(rules: dict, symbol: str, side: str, price: float,
              digits: int, ratio: float | None = None,
              noise: float | None = None) -> tuple:
    """Exit prices: point-based per instrument when configured (the user's
    scalping scale — S&P ~2pts, Dow/Nasdaq ~18pts), percent fallback.
    With `ratio` the STOP stays as configured and the target becomes that
    multiple of it (user, 2026-10-28: reward:risk between 2 and 5); without
    it the configured target is used.
    With `noise` (the median 30m range) the point stop WIDENS to the critic's
    floor when the configured one has fallen under it, and never narrows. The
    target follows: ratio x the new stop, or the configured target scaled by
    the same factor so the configured shape survives. The percent fallback
    ignores noise."""
    pe = (rules.get("point_exits") or {}).get(symbol)
    if pe and pe.get("tp") and pe.get("sl"):
        d = 1 if side == "long" else -1
        base_sl = float(pe["sl"])
        sl_pts = base_sl
        floor = noise_floor_points(rules, noise)
        widened = floor is not None and floor > base_sl
        if widened:
            sl_pts = floor
        if ratio:
            tp_pts = sl_pts * ratio
        elif widened:
            tp_pts = float(pe["tp"]) * sl_pts / base_sl
        else:
            tp_pts = float(pe["tp"])
        return (round(price - d * sl_pts, digits),
                round(price + d * tp_pts, digits))
    sl_pct = float(rules.get("default_sl_pct") or 0.5)
    tp_pct = sl_pct * ratio if ratio else float(rules.get("default_tp_pct") or 0.75)
    return derive_exits(side, price, sl_pct, tp_pct, digits)


def sized_lots(spec: dict, rules: dict) -> float:
    """Broker minimum volume scaled by the exposure multiplier
    (risk_settings.lot_multiplier), snapped to the volume step."""
    min_vol = float(spec.get("minVolume") or 0.01)
    step = float(spec.get("volumeStep") or min_vol)
    multiplier = max(1.0, float(rules.get("lot_multiplier") or 1))
    lots = min_vol * multiplier
    return max(min_vol, round(round(lots / step) * step, 2))


def risk_scaled_lots(spec: dict, rules: dict, base_sl_pts: float,
                     sl_pts: float) -> float:
    """sized_lots, shrunk in proportion when the stop was widened past the
    configured one, so the rand risk of a full stop stays what the owner set
    (rands at risk = size x stop distance). Rounds DOWN to the volume step
    and never goes under the broker minimum or over the unscaled size."""
    base = sized_lots(spec, rules)
    if base_sl_pts <= 0 or sl_pts <= base_sl_pts:
        return base
    min_vol = float(spec.get("minVolume") or 0.01)
    step = float(spec.get("volumeStep") or min_vol)
    lots = base * base_sl_pts / sl_pts
    lots = math.floor(lots / step + 1e-9) * step   # epsilon: 0.14 / 0.01 is 13.999...
    return round(min(base, max(min_vol, lots)), 2)


def setup_key(side: str, indicators: dict) -> tuple[str, str]:
    """Fingerprint the chart setup a trade is taken in: side, trend
    direction, structure. Coarse on purpose — few cells means each setup
    accumulates a record fast enough to learn from. Returns (key, plain
    description)."""
    spread = float(indicators.get("ema_spread_pct") or 0)
    trend = "up" if spread >= 0 else "down"
    structure = str(indicators.get("structure") or "mid-range")
    struct_slug = (structure.replace(" 2h ", " ").replace(" ", "-"))
    key = f"{side}|trend-{trend}|{struct_slug}"
    description = f"{side} while trend {trend}, {structure}"
    return key, description


def playbook_verdict(supabase, key: str) -> dict | None:
    """The setup's own record, or None if it has no verdict yet. The live
    (broker-verified) record rules once it's thick enough; until then the
    backtest record stands in — it needs 2× the trades to earn a verdict,
    because simulated fills are cheaper than real ones."""
    row = supabase.select_one("playbook", {"setup_key": key}) or {}
    trades = int(row.get("trades") or 0)
    if trades >= PLAYBOOK_MIN_TRADES:
        wins = int(row.get("wins") or 0)
        total_pnl = float(row.get("total_pnl") or 0)
        return {"trades": trades, "wins": wins, "total_pnl": total_pnl,
                "basis": "live",
                "refuse": (wins / trades) < PLAYBOOK_MAX_WIN_RATE and total_pnl < 0}
    bt_trades = int(row.get("bt_trades") or 0)
    if bt_trades >= PLAYBOOK_MIN_TRADES * 2:
        bt_wins = int(row.get("bt_wins") or 0)
        bt_ret = float(row.get("bt_return_pct") or 0)
        return {"trades": bt_trades, "wins": bt_wins, "total_pnl": bt_ret,
                "basis": "backtest",
                "refuse": (bt_wins / bt_trades) < PLAYBOOK_MAX_WIN_RATE and bt_ret < 0}
    return None


async def execute_override(broker, supabase, rules: dict, instrument: str,
                           side: str, brain_score: float | None) -> tuple:
    """A human overrules the bot's refusal: trade its current lean at
    minimum size with full exit discipline. Guardrails still bind.
    Returns (status, result_text) for the command row."""
    if rules.get("kill_switch"):
        return ("rejected", "kill switch engaged")
    instruments = rules.get("instruments") or []
    if instruments and instrument not in instruments:
        return ("rejected", f"{instrument} not in watched instruments")
    open_rows = supabase.select(
        "trades", {"closed_at": None, "instrument": instrument}, "reason") or []
    if any((row.get("reason") or "").startswith(("PILOT", "OVERRIDE"))
           for row in open_rows):
        return ("rejected", f"argus already holds a position on {instrument}")
    positions = await broker.positions()
    max_positions = rules.get("max_open_positions") or 0
    if max_positions and len(positions) >= max_positions:
        return ("rejected", f"{len(positions)} open positions (max {max_positions})")

    spec = await broker.symbol_spec(instrument)
    lots = sized_lots(spec, rules)
    digits = int(spec.get("digits", 2))
    quote = await broker.price(instrument)
    market_price = float(quote["ask"] if side == "long" else quote["bid"])
    stop_loss, take_profit = exits_for(
        rules, instrument, side, market_price, digits,
        ratio=target_ratio(brain_score, SCOUT_MIN_SCORE))

    result = await broker.market_order(instrument, side, lots, stop_loss, take_profit)
    position_id = str(result.get("positionId") or result.get("orderId"))
    position = await broker.get_position(position_id)
    entry = position.get("openPrice")

    score_note = ("" if brain_score is None
                  else f"; bot conviction was {brain_score:+.2f}")
    reason = (f"OVERRIDE: human overruled the threshold and traded the "
              f"{side} lean{score_note}")
    # Manual trades teach the playbook too: fingerprint the setup the human
    # chose to trade in, so its outcome banks against the same record.
    brain = supabase.select_one("brain_state", {"symbol": instrument}) or {}
    key, _desc = setup_key(side, brain.get("indicators") or {})
    supabase.insert("decisions", {
        "instrument": instrument,
        "action": "open-long" if side == "long" else "open-short",
        "detail": reason,
    })
    supabase.insert("trades", {
        "ref": position_id,
        "instrument": instrument,
        "side": side,
        "lots": lots,
        "entry": entry,
        "sl": stop_loss,
        "tp": take_profit,
        "currency": broker.account_currency or "USD",
        "opened_at": _utc_now(),
        "reason": reason,
        "origin": "bot",   # argus executes it; time-decay lifecycle applies
        "setup_key": key,  # ...and the playbook learns from the human's call
    })
    print(f"  OVERRIDE opened {side} {lots} {instrument} @ {entry}")
    # The command row is read in the portal, where the owner thinks in rands
    # per point, not lots (user, 2026-10-28).
    rpp = money.rand_per_point(lots, instrument, money.load_factors(supabase))
    size = f"R{rpp:,.2f} per point" if rpp is not None else "size n/a"
    return ("done", f"opened {side} {instrument} at {size} @ {entry} (position {position_id})")


async def consider(broker, supabase, rules: dict, signal: dict) -> bool:
    """Called by the runner when the analyzer emits a signal. Returns True
    if a pilot trade was opened."""
    if not rules.get("pilot_enabled"):
        return False
    if rules.get("kill_switch"):
        return False
    if rules.get("_schedule_off"):
        return False   # outside the run window — no new trades

    score = float(signal["score"])
    min_score = float(rules.get("pilot_min_score") or 0.5)
    scout = False
    if abs(score) < min_score:
        if (rules.get("scout_enabled", True)
                and (rules.get("guard_mode") or "learn") == "learn"
                and abs(score) >= SCOUT_MIN_SCORE):
            scout = True   # trades, but at minimum size
        else:
            return False

    symbol = signal["symbol"]
    instruments = rules.get("instruments") or []
    if instruments and symbol not in instruments:
        return False

    # One open pilot position per instrument (manual positions don't block —
    # this is a hedge account).
    open_rows = supabase.select(
        "trades", {"closed_at": None, "instrument": symbol}, "reason") or []
    if any((row.get("reason") or "").startswith("PILOT") for row in open_rows):
        return False

    positions = await broker.positions()
    max_positions = rules.get("max_open_positions") or 0
    if max_positions and len(positions) >= max_positions:
        supabase.insert("decisions", {
            "instrument": symbol,
            "action": "skip",
            "detail": f"PILOT refused {('long' if score > 0 else 'short')} {symbol}: "
                      f"already {len(positions)} open positions (max {max_positions})",
            "signal_id": signal.get("id"),
        })
        return False

    side = "long" if score > 0 else "short"

    # Event guard: scheduled high-impact US data moves markets violently —
    # stand aside rather than trade into the whipsaw.
    guard = rules.get("_event_guard")
    if guard:
        supabase.insert("decisions", {
            "instrument": symbol,
            "action": "skip",
            "detail": f"PILOT standing aside on {side} {symbol}: {guard}",
            "signal_id": signal.get("id"),
        })
        print(f"  PILOT standing aside ({symbol}): {guard}")
        return False

    # The playbook: has this setup already proven itself a loser?
    key, setup_desc = setup_key(side, signal.get("indicators") or {})
    verdict = playbook_verdict(supabase, key)
    probation = False
    if verdict and verdict["refuse"]:
        if (rules.get("probation_enabled", True)
                and (rules.get("guard_mode") or "learn") == "learn"):
            # Learn mode: a ban denies the size, not the lesson. The setup
            # trades at minimum volume so its record keeps accumulating
            # evidence to confirm — or overturn — its own ban.
            probation = True
        else:
            log_skip_once(supabase, symbol,
                          (f"PLAYBOOK refused '{setup_desc}': this setup is "
                           f"{verdict['wins']}W/{verdict['trades'] - verdict['wins']}L "
                           f"for {verdict['total_pnl']:+.2f}"
                           f"{'%' if verdict['basis'] == 'backtest' else ''} "
                           f"on the {verdict['basis']} record — argus has "
                           f"learned not to take it"),
                          signal_id=signal.get("id"))
            print(f"  PLAYBOOK refused {side} {symbol}: {key} "
                  f"{verdict['wins']}/{verdict['trades']} pnl {verdict['total_pnl']:+.2f}")
            return False

    spec = await broker.symbol_spec(symbol)
    digits = int(spec.get("digits", 2))

    quote = await broker.price(symbol)
    market_price = float(quote["ask"] if side == "long" else quote["bid"])
    # The lowest conviction that can trade is the scout floor when scouts
    # are allowed, otherwise the money bar - that trade gets RR_MIN.
    floor = SCOUT_MIN_SCORE if (
        rules.get("scout_enabled", True)
        and (rules.get("guard_mode") or "learn") == "learn") else min_score
    floor = min(floor, min_score)
    ratio = target_ratio(score, floor)

    # The stop follows the market's own range: when the configured stop has
    # fallen under the critic's noise floor, widen it and shrink the size in
    # proportion so the rand risk of a full stop is unchanged. Unknown range
    # (no history, or the lookup fails) keeps the configured stop.
    mins = noise = None
    try:
        mins = critic.horizon_minutes(supabase)
        noise = critic.noise_scale(supabase, symbol, mins)
    except Exception as exc:
        print(f"  WARNING: noise lookup failed for {symbol} ({exc}) - "
              f"keeping the configured stop")
        noise = None
    stop_loss, take_profit = exits_for(rules, symbol, side, market_price, digits,
                                       ratio=ratio, noise=noise)
    sl_pts = abs(market_price - stop_loss)
    pe = (rules.get("point_exits") or {}).get(symbol) or {}
    base_sl_pts = float(pe["sl"]) if pe.get("sl") and pe.get("tp") else sl_pts
    # Sub-tick differences are price rounding, not a widening.
    widened = sl_pts > base_sl_pts + 10 ** -digits
    if not widened:
        sl_pts = base_sl_pts
    lots = risk_scaled_lots(spec, rules, base_sl_pts, sl_pts)
    if probation or scout:
        lots = float(spec.get("minVolume") or 0.01)

    if widened:
        # A wider stop can push one full stop past the day's loss cap even at
        # the smallest size. Money, not lots: refuse it in rands.
        try:
            factors = money.load_factors(supabase)
        except Exception:
            factors = None
        rpp = money.rand_per_point(lots, symbol, factors)
        cap = float(rules.get("max_daily_loss") or 0)
        if rpp is not None and cap > 0 and rpp * sl_pts > cap:
            log_skip_once(supabase, symbol,
                          f"SIZE refused {side} {symbol}: a full {sl_pts:.0f} pt stop "
                          f"would cost R{rpp * sl_pts:.0f} at the size left after "
                          f"scaling, over the R{cap:.0f} daily cap",
                          signal_id=signal.get("id"))
            print(f"  SIZE refused {side} {symbol}: R{rpp * sl_pts:.0f} at a "
                  f"{sl_pts:.0f} pt stop is over the R{cap:.0f} daily cap")
            return False

    # The critic gets the last word before money moves. It has no authority
    # of its own — it hands back facts, and a blocking one refuses here.
    try:
        equity = float((await broker.account_information()).get("equity") or 0) or None
    except Exception:
        equity = None
    findings = critic.review_trade(
        supabase, rules, symbol=symbol, side=side, price=market_price,
        stop_loss=stop_loss, take_profit=take_profit, lots=lots,
        contract_size=float(spec.get("contractSize") or 0) or None,
        equity=equity, signal_id=signal.get("id"))
    blocking = [f for f in findings if f.blocking]
    if blocking:
        log_skip_once(supabase, symbol,
                      f"CRITIC refused {side} {symbol}: "
                      + "; ".join(f.finding for f in blocking),
                      signal_id=signal.get("id"))
        print(f"  CRITIC refused {side} {symbol}: "
              + ", ".join(f.check for f in blocking))
        return False
    for f in findings:
        print(f"  critic {f.severity}: {f.check} — {f.finding[:90]}")

    result = await broker.market_order(symbol, side, lots, stop_loss, take_profit)
    position_id = str(result.get("positionId") or result.get("orderId"))
    position = await broker.get_position(position_id)
    entry = position.get("openPrice")

    tier = ('' if not (probation or scout) else
            ' (probation: banned setup, minimum size — testing its own ban)' if probation
            else ' (scout: below the money bar, minimum size — learning volume)')
    reason = (f"PILOT{tier}: {signal['summary']} (score {score:+.2f}, "
              f"target {ratio:.1f}x stop)")
    if widened:
        reason += (f"; stop widened to {sl_pts:.0f} pts for a {noise:.1f} pt "
                   f"{mins}m range; size scaled to hold risk")
    if quote.get("synthetic"):
        # The broker's quote stream is down; the exits were set from the
        # newest 1m candle (MetaApiBroker.price). The fill below is the real one.
        reason += "; exits priced from the 1m candle (no live quote from the broker)"
    supabase.insert("decisions", {
        "instrument": symbol,
        "action": "open-long" if side == "long" else "open-short",
        "detail": reason,
        "signal_id": signal.get("id"),
    })
    supabase.insert("trades", {
        "ref": position_id,
        "instrument": symbol,
        "side": side,
        "lots": lots,
        "entry": entry,
        "sl": stop_loss,
        "tp": take_profit,
        "currency": broker.account_currency or "USD",
        "opened_at": _utc_now(),
        "reason": reason,
        "origin": "bot",
        "setup_key": key,
    })
    if signal.get("id"):
        supabase.update("signals", {"id": signal["id"]}, {"actioned": True})

    print(f"  PILOT opened {side} {lots} {symbol} @ {entry} "
          f"[SL {stop_loss}, TP {take_profit}] on its own signal")
    return True
