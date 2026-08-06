"""Manual trade operations with a full audit trail.

Every open/close writes three things to the shared DB, exactly like the
Stage 4 engine will: a `decisions` row (the why), a `trades` row (the what),
and a fresh `account_snapshots` row (the account after). The portal renders
all three live.

Human-commanded only for now — the staged plan gates automated trading
behind Stage 2 (news) and Stage 3 (a backtested edge). A --reason is
required on every open: no trade enters the record without its why.
"""

from datetime import datetime, timezone

from .broker.metaapi_client import MetaApiBroker
from .storage.supabase_client import SupabaseClient


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clients(settings):
    metaapi_cfg = settings.get("metaapi", {})
    broker = MetaApiBroker(metaapi_cfg.get("token", ""), metaapi_cfg.get("account_id", ""))
    supabase = SupabaseClient(
        settings["supabase"]["url"],
        settings["supabase"]["service_role_key"],
    )
    return broker, supabase


def _snapshot(supabase: SupabaseClient, info: dict) -> None:
    supabase.insert("account_snapshots", {
        "currency": info.get("currency"),
        "balance": info.get("balance"),
        "equity": info.get("equity"),
        "margin_used": info.get("margin", 0),
        "open_pnl": round(float(info.get("equity", 0)) - float(info.get("balance", 0)), 2),
        "today_pnl": 0,
        "broker": f"{info.get('broker', '?')} ({info.get('server', '?')}, demo via MetaApi)",
    })


class TradeRefused(RuntimeError):
    """A guardrail said no. The refusal is itself logged as a decision."""


def _check_guardrails(supabase: SupabaseClient, symbol: str, open_count: int) -> dict:
    """The risk_settings row is the contract the portal edits and every
    entry must respect. Violations refuse the trade — loudly, and on the
    record. Returns the rules for downstream use (default exits)."""
    rules = supabase.select_one("risk_settings", {"id": 1}) or {}

    if rules.get("kill_switch"):
        raise TradeRefused("kill switch is ON (portal → Risk & Settings)")

    instruments = rules.get("instruments") or []
    if instruments and symbol not in instruments:
        raise TradeRefused(
            f"{symbol} is not in the watched instruments list {instruments} "
            "(portal → Risk & Settings)")

    max_positions = rules.get("max_open_positions") or 0
    if max_positions and open_count >= max_positions:
        raise TradeRefused(
            f"already {open_count} open positions (max {max_positions})")

    return rules


def derive_exits(side: str, price: float, sl_pct: float, tp_pct: float,
                 digits: int) -> tuple:
    """Default broker-side exits from the risk profile: a long stops below
    and targets above; a short mirrors. Percentages are of current price."""
    if side == "long":
        sl = price * (1 - sl_pct / 100)
        tp = price * (1 + tp_pct / 100)
    else:
        sl = price * (1 + sl_pct / 100)
        tp = price * (1 - tp_pct / 100)
    return round(sl, digits), round(tp, digits)


async def open_trade(settings: dict, symbol: str, side: str, lots: float, reason: str,
                     stop_loss: float | None = None,
                     take_profit: float | None = None,
                     no_exits: bool = False) -> None:
    broker, supabase = _clients(settings)
    info = await broker.connect()

    try:
        rules = _check_guardrails(supabase, symbol,
                                  open_count=len(await broker.positions()))
    except TradeRefused as refusal:
        supabase.insert("decisions", {
            "instrument": symbol,
            "action": "skip",
            "detail": f"REFUSED manual {side} {lots} {symbol}: {refusal}",
        })
        print(f"REFUSED:   {refusal}")
        return

    # Risk profile fills in the exits unless the caller set them (or opted
    # out with --no-exits): SL at -default_sl_pct, TP at +default_tp_pct.
    if not no_exits and (stop_loss is None or take_profit is None):
        quote = await broker.price(symbol)
        market_price = float(quote["ask"] if side == "long" else quote["bid"])
        spec = await broker.symbol_spec(symbol)
        digits = int(spec.get("digits", 2))
        auto_sl, auto_tp = derive_exits(
            side, market_price,
            float(rules.get("default_sl_pct", 0.5)),
            float(rules.get("default_tp_pct", 0.75)),
            digits)
        if stop_loss is None:
            stop_loss = auto_sl
        if take_profit is None:
            take_profit = auto_tp

    result = await broker.market_order(symbol, side, lots, stop_loss, take_profit)
    position_id = str(result.get("positionId") or result.get("orderId"))

    position = await broker.get_position(position_id)
    entry = position.get("openPrice")

    exits = []
    if stop_loss is not None:
        exits.append(f"SL {stop_loss}")
    if take_profit is not None:
        exits.append(f"TP {take_profit}")
    exit_note = (" [" + ", ".join(exits) + "]") if exits else " [no SL/TP]"

    supabase.insert("decisions", {
        "instrument": symbol,
        "action": "open-long" if side == "long" else "open-short",
        "detail": f"{reason}{exit_note}",
    })
    supabase.insert("trades", {
        "ref": position_id,
        "instrument": symbol,
        "side": side,
        "lots": lots,
        "entry": entry,
        "sl": stop_loss,
        "tp": take_profit,
        "currency": info.get("currency", "USD"),
        "opened_at": _utc_now(),
        "reason": reason,
        "origin": "manual",   # provenance kept in data, not shouted in UI
    })
    _snapshot(supabase, await broker.account_information())

    print(f"opened:    {side} {lots} {symbol} @ {entry}{exit_note} (position {position_id})")
    print("logged — the portal's Overwatch and Trades pages show it now.")


async def close_trade(settings: dict, position_ref: str) -> None:
    broker, supabase = _clients(settings)
    await broker.connect()

    row = supabase.select_one("trades", {"ref": position_ref})

    await broker.close_position(position_ref)
    deal = await broker.closing_deal(position_ref)

    now = _utc_now()
    if row:
        hold_hours = 0.0
        try:
            opened = datetime.fromisoformat(row["opened_at"].replace("Z", "+00:00"))
            hold_hours = round((datetime.now(timezone.utc) - opened).total_seconds() / 3600, 2)
        except (KeyError, ValueError):
            pass
        supabase.update("trades", {"ref": position_ref}, {
            "exit": deal.get("price"),
            "pnl": deal.get("profit"),
            "closed_at": now,
            "hold_hours": hold_hours,
        })
        supabase.insert("decisions", {
            "instrument": row.get("instrument", "?"),
            "action": "close",
            "detail": f"MANUAL: closed position {position_ref}, "
                      f"realized {deal.get('profit')} {row.get('currency', '')}",
        })
    else:
        print(f"warning: no trades row for ref {position_ref} — closed at broker only")

    _snapshot(supabase, await broker.account_information())
    print(f"closed:    position {position_ref} @ {deal.get('price')} pnl={deal.get('profit')}")


async def list_positions(settings: dict) -> None:
    broker, _ = _clients(settings)
    await broker.connect()
    positions = await broker.positions()
    if not positions:
        print("no open positions")
        return
    for p in positions:
        side = "long" if p.get("type") == "POSITION_TYPE_BUY" else "short"
        print(f"  {p.get('id')}  {side:5s} {p.get('volume')} {p.get('symbol')} "
              f"@ {p.get('openPrice')}  pnl={p.get('profit')}")
