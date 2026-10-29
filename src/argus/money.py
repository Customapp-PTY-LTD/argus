"""Rands per point: what one index point is worth for a trade of a given size.

The owner reads rands per point, not lots (user, 2026-10-28: "lots will just
confuse me"). Lots are the broker's unit and a poor one to think in: Exness's
smallest US500m order is 0.14 lots, which is about R2.31 per point.

The value of one point per 1.0 lot is the USD/ZAR rate for these USD index
CFDs (contract size 1). It is MEASURED from closed trades rather than
assumed - realised pnl / points moved / lots - so it follows the exchange
rate and never needs configuring. admin-portal/js/rand-per-point.js does
the same sum; tests/test_money.py and tests/portal/rand-per-point.test.js
run one shared fixture through both so the two cannot drift apart.
"""

import statistics

# pnl is stored in cents, so a small move makes pnl / move noisy.
MIN_MOVE_PTS = 3.0
# Fewer samples than this and the answer is "unknown", never a guess: a
# different instrument's factor would be silently wrong (an FX pair's point
# is worth thousands of times less).
MIN_SAMPLES = 3


def factors_from_closed(rows) -> dict:
    """{instrument: rands per point per 1.0 lot} from closed-trade rows
    carrying instrument, side, lots, entry, exit and pnl."""
    per: dict = {}
    for r in rows:
        try:
            lots = float(r["lots"])
            entry, exit_, pnl = float(r["entry"]), float(r["exit"]), float(r["pnl"])
        except (KeyError, TypeError, ValueError):
            continue          # open trade, or a row missing its numbers
        direction = 1 if r.get("side") == "long" else -1
        move = (exit_ - entry) * direction
        if lots <= 0 or abs(move) < MIN_MOVE_PTS:
            continue
        k = pnl / (move * lots)
        if k <= 0:
            continue          # pnl and the move disagree in sign: costs, not value
        per.setdefault(r.get("instrument"), []).append(k)
    return {inst: round(statistics.median(ks), 4)
            for inst, ks in per.items() if len(ks) >= MIN_SAMPLES}


def load_factors(supabase) -> dict:
    """The factors from the most recent closed trades in the database."""
    rows = supabase.select(
        "trades", {"closed_at": "not.is.null"},
        "instrument,side,lots,entry,exit,pnl",
        order="closed_at.desc", limit=80) or []
    return factors_from_closed(rows)


def rand_per_point(lots, instrument, factors) -> float | None:
    """Rands one point is worth for this trade, or None when unknown."""
    try:
        lots = float(lots)
    except (TypeError, ValueError):
        return None
    k = (factors or {}).get(instrument)
    if not k or k <= 0 or lots <= 0:
        return None
    return lots * k
