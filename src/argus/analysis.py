"""Chart-trend analysis: the bot's first opinions, graded by reality.

Every few runner cycles the analyzer reads the candle knowledge base,
computes trend evidence (EMA cross, RSI, momentum), and — when the picture
changes — records a technical signal with its reasoning and a 30-minute
prediction horizon. Later cycles grade each prediction against what the
market actually did (forward return), writing the outcome back onto the
signal row.

Analysis and record-keeping only, no trading: the Stage 3 gate stands — no
automated trades until this graded record shows a defensible edge. The
history accumulating here is exactly what Stage 3 will measure and what
Stage 6's offline retraining will tune.
"""

import datetime
import json

from .storage.supabase_client import SupabaseClient, SupabaseError

# Fallbacks — the live values come from the brain_settings row, which the
# portal's Bot Brain page edits (human correction of the thinking).
DEFAULTS = {
    "min_opinion": 0.20,      # below this the bot has no opinion worth logging
    "horizon_minutes": 30,    # how far ahead each opinion predicts
    "cooldown_minutes": 15,   # one signal per instrument per window...
    "w_trend": 0.50,          # evidence weights
    "w_rsi": 0.25,
    "w_momentum": 0.25,
    "w_structure": 0.25,      # support/resistance/breakout reading
}
FLIP_DELTA = 0.30             # ...unless the score moves this much or flips sign
MIN_BARS = 60

# ── Strategy 2: trend-filtered RSI pullback (Elder) ──
# Buy a hard RSI dip while the trend is clearly up; short a hard RSI spike
# while the trend is clearly down. Counter-momentum entry, with the tide.
PULLBACK_RSI_LONG = 38        # RSI at/below this in an uptrend = a dip worth buying
PULLBACK_RSI_SHORT = 62       # RSI at/above this in a downtrend = a spike worth shorting
PULLBACK_MIN_TREND = 0.02     # EMA spread % that counts as a clear trend


def pullback_score(spread_pct: float, rsi14: float) -> float:
    """Score in [-1, 1]: deeper dips in stronger trends score higher."""
    if spread_pct >= PULLBACK_MIN_TREND and rsi14 <= PULLBACK_RSI_LONG:
        mag = (0.45 + (PULLBACK_RSI_LONG - rsi14) * 0.025
               + min(0.15, spread_pct / 0.10 * 0.15))
        return round(min(1.0, mag), 2)
    if spread_pct <= -PULLBACK_MIN_TREND and rsi14 >= PULLBACK_RSI_SHORT:
        mag = (0.45 + (rsi14 - PULLBACK_RSI_SHORT) * 0.025
               + min(0.15, -spread_pct / 0.10 * 0.15))
        return round(-min(1.0, mag), 2)
    return 0.0


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _parse_ts(value: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _clamp(v: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def ema(values: list, period: int) -> float:
    k = 2 / (period + 1)
    acc = sum(values[:period]) / period
    for v in values[period:]:
        acc = v * k + acc * (1 - k)
    return acc


def rsi(values: list, period: int = 14) -> float:
    gains, losses = 0.0, 0.0
    for prev, cur in zip(values[-period - 1:-1], values[-period:]):
        delta = cur - prev
        if delta >= 0:
            gains += delta
        else:
            losses -= delta
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100 - 100 / (1 + rs)


def analyze_closes(closes: list, weights: dict | None = None) -> dict:
    """Trend evidence from 1m closes → composite score in [-1, 1] with the
    reasoning spelled out. Thresholds are index-scaled (percent moves).
    Evidence weights come from brain_settings (normalized here).

    Four readings, from the classic technical-analysis vocabulary (see
    decision log 2026-08-06, Fidelity chart patterns / OANDA TA intro):
    trend (EMA cross), RSI, momentum (rate of change), and structure —
    where price sits in the recent range: breakouts above resistance and
    breakdowns below support are the strongest structural evidence."""
    weights = weights or DEFAULTS
    w_trend = float(weights.get("w_trend", 0.5))
    w_rsi = float(weights.get("w_rsi", 0.25))
    w_mom = float(weights.get("w_momentum", 0.25))
    w_struct = float(weights.get("w_structure", 0.25))
    total = (w_trend + w_rsi + w_mom + w_struct) or 1.0

    price = closes[-1]
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    spread_pct = (ema20 - ema50) / price * 100
    ema_sig = _clamp(spread_pct / 0.05)

    rsi14 = rsi(closes, 14)
    rsi_sig = _clamp((rsi14 - 50) / 25)

    roc_pct = (price - closes[-30]) / closes[-30] * 100
    roc_sig = _clamp(roc_pct / 0.15)

    # Structure: prior 2h range as support/resistance (current bar excluded
    # so a new extreme reads as a break of the PRIOR range).
    window = closes[:-1][-120:]
    range_high, range_low = max(window), min(window)
    span = range_high - range_low
    if price > range_high:
        struct_sig, structure = 1.0, "breakout above 2h resistance"
    elif price < range_low:
        struct_sig, structure = -1.0, "breakdown below 2h support"
    elif span <= 0:
        struct_sig, structure = 0.0, "flat range"
    else:
        pos = (price - range_low) / span
        struct_sig = round((pos - 0.5) * 0.8, 2)
        structure = ("pressing 2h resistance" if pos >= 0.8
                     else "sitting on 2h support" if pos <= 0.2
                     else "mid-range")

    score = round(_clamp(
        (w_trend * ema_sig + w_rsi * rsi_sig + w_mom * roc_sig
         + w_struct * struct_sig) / total), 2)

    direction = "bullish" if score > 0 else "bearish"
    strength = "strongly " if abs(score) >= 0.6 else ""
    summary = (f"{strength}{direction}: EMA20{'>' if spread_pct >= 0 else '<'}EMA50 "
               f"({spread_pct:+.3f}%), RSI {rsi14:.0f}, 30m {roc_pct:+.2f}%, "
               f"{structure}")

    return {
        "score": score,
        "summary": summary,
        "indicators": {
            "price": price,
            "ema20": round(ema20, 2), "ema50": round(ema50, 2),
            "ema_spread_pct": round(spread_pct, 4),
            "rsi14": round(rsi14, 1),
            "roc30_pct": round(roc_pct, 4),
            "range_high": round(range_high, 2),
            "range_low": round(range_low, 2),
            "structure": structure,
            # component signals, stored so the learner can grade each
            # indicator's call without recomputing
            "sig_trend": round(ema_sig, 3),
            "sig_rsi": round(rsi_sig, 3),
            "sig_momentum": round(roc_sig, 3),
            "sig_structure": round(struct_sig, 3),
        },
    }


class TrendAnalyzer:
    def __init__(self, supabase: SupabaseClient):
        self._supabase = supabase

    def _settings(self) -> dict:
        """Live tunables — the human's corrections from the Bot Brain page."""
        try:
            row = self._supabase.select_one("brain_settings", {"id": 1}) or {}
        except SupabaseError:
            row = {}
        merged = dict(DEFAULTS)
        for key in DEFAULTS:
            if row.get(key) is not None:
                merged[key] = float(row[key])
        return merged

    def _timeframe_minutes(self) -> int:
        try:
            row = self._supabase.select_one(
                "brain_settings", {"id": 1}, "analysis_timeframe") or {}
            tf = str(row.get("analysis_timeframe") or "1m")
            return {"1m": 1, "5m": 5, "15m": 15, "1h": 60}.get(tf, 1)
        except SupabaseError:
            return 1

    def _closes(self, symbol: str, limit: int = 120) -> list:
        """Closes at the configured analysis timeframe, resampled from the
        continuously-collected 1m stream (so live analysis runs the same
        bar size the winning backtest config was tested on)."""
        tf_min = self._timeframe_minutes()
        # select_all, not select: 120 hourly bars needs 7200 one-minute
        # rows and PostgREST hands back at most 1000 per response, so a
        # plain select silently returned ~30 bars against MIN_BARS=60 and
        # the analyzer stopped publishing for a month.
        rows = self._supabase.select_all(
            "market_candles",
            {"symbol": symbol, "timeframe": "1m"},
            "time,close", order="time.desc", limit=limit * tf_min) or []
        if tf_min == 1:
            return [float(r["close"]) for r in reversed(rows)]
        buckets: dict = {}
        for r in reversed(rows):   # oldest → newest; last close per bucket wins
            t = _parse_ts(r["time"])
            key = t.replace(minute=(t.minute // tf_min) * tf_min,
                            second=0, microsecond=0) if tf_min < 60 else \
                t.replace(minute=0, second=0, microsecond=0)
            buckets[key] = float(r["close"])
        return [buckets[k] for k in sorted(buckets)]

    def _close_at(self, symbol: str, at: datetime.datetime):
        rows = self._supabase.select(
            "market_candles",
            {"symbol": symbol, "timeframe": "1m", "time": f"lte.{at.isoformat()}"},
            "time,close", order="time.desc", limit=1) or []
        return rows[0] if rows else None

    def maybe_emit(self, symbol: str, settings: dict | None = None) -> dict | None:
        """Analyze one instrument; publish the current thinking to
        brain_state on every pass, and record a signal when the bot has an
        opinion and the picture changed since the last one. Returns the
        emitted signal (id/symbol/score/summary) or None."""
        cfg = settings or self._settings()
        closes = self._closes(symbol)
        if len(closes) < MIN_BARS:
            return None

        result = analyze_closes(closes, cfg)
        score = result["score"]

        # The brain is always visible, opinionated or not.
        self._supabase.insert("brain_state", {
            "symbol": symbol,
            "at": _utc_now().isoformat(),
            "score": score,
            "summary": result["summary"],
            "indicators": result["indicators"],
        }, on_conflict="symbol", merge=True)

        if abs(score) < cfg["min_opinion"]:
            return None

        cooldown_start = _utc_now() - datetime.timedelta(minutes=cfg["cooldown_minutes"])
        recent = self._supabase.select(
            "signals",
            {"kind": "technical",
             "instruments": "cs.{%s}" % symbol,
             "at": f"gte.{cooldown_start.isoformat()}"},
            "score", order="at.desc", limit=1) or []
        if recent:
            prev = float(recent[0]["score"])
            flipped = (prev > 0) != (score > 0)
            if not flipped and abs(score - prev) < FLIP_DELTA:
                return None

        inserted = self._supabase.insert("signals", {
            "source": "technical",
            "kind": "technical",
            "headline": f"{symbol} 1m trend {result['summary']}",
            "instruments": [symbol],
            "score": score,
            "horizon_minutes": int(cfg["horizon_minutes"]),
            "raw": result["indicators"],
        })
        print(f"  signal: {symbol} {result['summary']}")
        signal_id = None
        if isinstance(inserted, list) and inserted:
            signal_id = inserted[0].get("id")
        return {"id": signal_id, "symbol": symbol, "score": score,
                "summary": result["summary"],
                "indicators": result["indicators"]}

    def maybe_emit_pullback(self, symbol: str) -> dict | None:
        """Strategy 2's voice: emit a pullback signal when a clear trend
        meets a hard RSI dip/spike. Shares the blend strategy's cooldown
        (both write kind='technical'), so the two strategies take turns
        rather than talking over each other."""
        cfg = self._settings()
        closes = self._closes(symbol)
        if len(closes) < MIN_BARS:
            return None
        result = analyze_closes(closes, cfg)
        ind = result["indicators"]
        score = pullback_score(float(ind["ema_spread_pct"]), float(ind["rsi14"]))
        if abs(score) < cfg["min_opinion"]:
            return None

        cooldown_start = _utc_now() - datetime.timedelta(minutes=cfg["cooldown_minutes"])
        recent = self._supabase.select(
            "signals",
            {"kind": "technical",
             "instruments": "cs.{%s}" % symbol,
             "at": f"gte.{cooldown_start.isoformat()}"},
            "id", limit=1) or []
        if recent:
            return None

        summary = (f"pullback: {'up' if score > 0 else 'down'}trend "
                   f"(EMA spread {float(ind['ema_spread_pct']):+.3f}%) with RSI "
                   f"{float(ind['rsi14']):.0f} — {'buying the dip' if score > 0 else 'shorting the spike'}")
        inserted = self._supabase.insert("signals", {
            "source": "pullback",
            "kind": "technical",
            "headline": f"{symbol} {summary}",
            "instruments": [symbol],
            "score": score,
            "horizon_minutes": int(cfg["horizon_minutes"]),
            "raw": ind,
        })
        print(f"  signal (pullback): {symbol} {summary}")
        signal_id = inserted[0].get("id") if isinstance(inserted, list) and inserted else None
        return {"id": signal_id, "symbol": symbol, "score": score,
                "summary": summary, "indicators": ind}

    # Self-calibration bounds: confidence is earned and lost in small steps.
    SELF_TUNE_MIN_GRADED = 10
    SELF_TUNE_STEP = 0.05
    SELF_TUNE_FLOOR = 0.25
    SELF_TUNE_CEIL = 0.70

    def self_tune(self) -> None:
        """Argus adjusts its own trade threshold from its graded record:
        recent accuracy ≥60% lowers the bar one step (confidence earned),
        ≤40% raises it (trust must be re-earned). Bounded, logged, and
        toggleable from the Bot Brain page. Weight retraining stays offline
        (Stage 6) — this is confidence calibration only."""
        brain = self._supabase.select_one("brain_settings", {"id": 1}, "self_tune") or {}
        if not brain.get("self_tune"):
            return
        rules = self._supabase.select_one(
            "risk_settings", {"id": 1}, "pilot_min_score") or {}
        current = float(rules.get("pilot_min_score") or 0.5)

        graded = self._supabase.select(
            "signals",
            {"kind": "technical", "outcome_at": "not.is.null"},
            "outcome_correct", order="outcome_at.desc",
            limit=20) or []
        if len(graded) < self.SELF_TUNE_MIN_GRADED:
            return
        accuracy = sum(1 for g in graded if g.get("outcome_correct")) / len(graded)

        new = current
        if accuracy >= 0.60:
            new = max(round(current - self.SELF_TUNE_STEP, 2), self.SELF_TUNE_FLOOR)
        elif accuracy <= 0.40:
            new = min(round(current + self.SELF_TUNE_STEP, 2), self.SELF_TUNE_CEIL)
        if abs(new - current) < 0.001:
            return

        self._supabase.update("risk_settings", {"id": 1}, {
            "pilot_min_score": new,
            "updated_at": _utc_now().isoformat(),
        })
        direction = "lowering" if new < current else "raising"
        self._supabase.insert("decisions", {
            "instrument": "ALL",
            "action": "hold",
            "detail": (f"SELF-TUNE: prediction accuracy {accuracy:.0%} over the "
                       f"last {len(graded)} graded opinions — {direction} trade "
                       f"threshold {current:.2f} → {new:.2f}"),
        })
        print(f"  SELF-TUNE: accuracy {accuracy:.0%}/{len(graded)} → "
              f"threshold {current:.2f} → {new:.2f}")

    # Chart-analysis learning: batch pass over the graded record.
    LEARN_MIN_GRADED = 12     # don't learn from thin evidence
    LEARN_MIN_SAMPLES = 5     # per indicator: opinionated samples required
    LEARN_MAX_STEP = 0.10     # max absolute weight move per pass
    LEARN_FLOOR = 0.10        # no indicator is ever fully silenced

    def learn_weights(self) -> None:
        """Argus learns which indicators to trust. Hourly batch pass over
        graded technical signals: each stored indicator snapshot is scored
        against what the market actually did, per-indicator hit rates
        become evidence weights (floored, step-limited), and every
        adjustment is a logged decision. This is the offline-retraining
        pattern in miniature — a scheduled pass over the logged record,
        never per-trade adaptation. Human weight edits always apply
        immediately; the learner nudges from wherever the human set them."""
        brain = self._supabase.select_one("brain_settings", {"id": 1}) or {}
        if not brain.get("learn_weights"):
            return
        rows = self._supabase.select(
            "signals",
            {"kind": "technical", "outcome_at": "not.is.null"},
            "raw,outcome_return", order="at.desc", limit=200) or []
        graded = [r for r in rows
                  if r.get("raw") and r.get("outcome_return") not in (None, 0)]
        if len(graded) < self.LEARN_MIN_GRADED:
            return

        # Grade each indicator's own call against the forward return, using
        # the component signals stored on the snapshot (recomputed for rows
        # that predate storing them; structure only learns from new rows).
        samples = {"w_trend": [], "w_rsi": [], "w_momentum": [], "w_structure": []}
        for r in graded:
            ind = r["raw"]
            fwd = float(r["outcome_return"])
            try:
                components = [
                    ("w_trend", float(ind.get("sig_trend",
                        _clamp(float(ind["ema_spread_pct"]) / 0.05)))),
                    ("w_rsi", float(ind.get("sig_rsi",
                        _clamp((float(ind["rsi14"]) - 50) / 25)))),
                    ("w_momentum", float(ind.get("sig_momentum",
                        _clamp(float(ind["roc30_pct"]) / 0.15)))),
                ]
                if ind.get("sig_structure") is not None:
                    components.append(("w_structure", float(ind["sig_structure"])))
            except (KeyError, TypeError, ValueError):
                continue
            for key, sig in components:
                if abs(sig) >= 0.1:   # the indicator had an opinion
                    samples[key].append((sig > 0) == (fwd > 0))
        # Learn over the indicators with enough evidence; leave the rest as-is.
        learnable = {k: s for k, s in samples.items()
                     if len(s) >= self.LEARN_MIN_SAMPLES}
        if len(learnable) < 3:
            return

        hit = {k: sum(s) / len(s) for k, s in learnable.items()}
        edges = {k: max(0.0, v - 0.5) for k, v in hit.items()}
        total_edge = sum(edges.values())
        if total_edge > 0:
            spread = 1.0 - len(learnable) * self.LEARN_FLOOR
            targets = {k: self.LEARN_FLOOR + spread * edges[k] / total_edge
                       for k in learnable}
        else:
            # No indicator shows an edge — no one deserves extra trust.
            targets = {k: 1 / len(learnable) for k in learnable}

        current = {k: float(brain.get(k) or DEFAULTS[k]) for k in learnable}
        stepped = {k: current[k] + max(-self.LEARN_MAX_STEP,
                                       min(self.LEARN_MAX_STEP,
                                           targets[k] - current[k]))
                   for k in learnable}
        total = sum(stepped.values()) or 1.0
        new = {k: round(v / total, 2) for k, v in stepped.items()}
        if all(abs(new[k] - current[k]) < 0.01 for k in learnable):
            return

        self._supabase.update("brain_settings", {"id": 1}, {
            **new, "updated_at": _utc_now().isoformat(),
        })
        names = {"w_trend": "trend", "w_rsi": "RSI",
                 "w_momentum": "momentum", "w_structure": "structure"}
        report = ", ".join(
            f"{names[k]} right {hit[k]:.0%} (n={len(learnable[k])})" for k in learnable)
        moves = ", ".join(
            f"{names[k]} {current[k]:.2f}→{new[k]:.2f}" for k in learnable
            if abs(new[k] - current[k]) >= 0.01)
        self._supabase.insert("decisions", {
            "instrument": "ALL",
            "action": "hold",
            "detail": (f"LEARN: over {len(graded)} graded opinions — {report} "
                       f"→ re-weighting evidence: {moves}"),
        })
        print(f"  LEARN: {report} → {moves}")

    def grade_due(self, batch: int = 20) -> int:
        """Grade signals whose prediction horizon has passed — technical
        and news alike: forward return over the horizon, correct = same
        sign as the score. Each signal grades against its own horizon."""
        max_horizon = int(self._settings()["horizon_minutes"])
        deadline = _utc_now() - datetime.timedelta(minutes=1)
        due = self._supabase.select(
            "signals",
            {"kind": "in.(technical,news,human_exit,exit_rule)", "outcome_at": None,
             "at": f"lte.{deadline.isoformat()}"},
            "id,at,score,instruments,horizon_minutes", order="at.asc", limit=batch) or []

        graded = 0
        for row in due:
            instruments = row.get("instruments") or []
            if not instruments:
                continue
            horizon = int(row.get("horizon_minutes") or max_horizon)
            symbol = instruments[0]
            at = _parse_ts(row["at"])
            if _utc_now() < at + datetime.timedelta(minutes=horizon):
                continue  # this signal's horizon hasn't passed yet
            entry = self._close_at(symbol, at)
            horizon_end = at + datetime.timedelta(minutes=horizon)
            exit_candle = self._close_at(symbol, horizon_end)
            if not entry or not exit_candle:
                continue
            # Don't grade against a stale candle from before the horizon end
            if _parse_ts(exit_candle["time"]) < horizon_end - datetime.timedelta(minutes=3):
                continue

            entry_close = float(entry["close"])
            exit_close = float(exit_candle["close"])
            fwd_return = (exit_close - entry_close) / entry_close * 100
            score = float(row["score"])
            correct = (score > 0 and fwd_return > 0) or (score < 0 and fwd_return < 0)

            self._supabase.update("signals", {"id": row["id"]}, {
                "outcome_return": round(fwd_return, 4),
                "outcome_correct": correct,
                "outcome_at": _utc_now().isoformat(),
            })
            graded += 1
            print(f"  graded: {symbol} predicted {score:+.2f}, "
                  f"market did {fwd_return:+.3f}% → {'✓' if correct else '✗'}")
        return graded
