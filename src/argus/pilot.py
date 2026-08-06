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

from .trading import derive_exits


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


async def consider(broker, supabase, rules: dict, signal: dict) -> bool:
    """Called by the runner when the analyzer emits a signal. Returns True
    if a pilot trade was opened."""
    if not rules.get("pilot_enabled"):
        return False
    if rules.get("kill_switch"):
        return False

    score = float(signal["score"])
    min_score = float(rules.get("pilot_min_score") or 0.5)
    if abs(score) < min_score:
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
    spec = await broker.symbol_spec(symbol)
    lots = float(spec.get("minVolume") or 0.01)
    digits = int(spec.get("digits", 2))

    quote = await broker.price(symbol)
    market_price = float(quote["ask"] if side == "long" else quote["bid"])
    stop_loss, take_profit = derive_exits(
        side, market_price,
        float(rules.get("default_sl_pct") or 0.5),
        float(rules.get("default_tp_pct") or 0.75),
        digits)

    result = await broker.market_order(symbol, side, lots, stop_loss, take_profit)
    position_id = str(result.get("positionId") or result.get("orderId"))
    position = await broker.get_position(position_id)
    entry = position.get("openPrice")

    reason = f"PILOT: {signal['summary']} (score {score:+.2f})"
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
    })
    if signal.get("id"):
        supabase.update("signals", {"id": signal["id"]}, {"actioned": True})

    print(f"  PILOT opened {side} {lots} {symbol} @ {entry} "
          f"[SL {stop_loss}, TP {take_profit}] on its own signal")
    return True
