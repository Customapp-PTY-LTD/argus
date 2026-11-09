"""The argus runner: heartbeat + trade lifecycle sync.

Each cycle:
  1. read risk_settings.kill_switch → state (paused blocks new trades too,
     enforced in trading.py)
  2. write bot_status heartbeat
  3. if the broker is reachable:
       - refresh open trades' floating P&L (portal shows it live)
       - detect positions that closed broker-side (SL/TP hit, or closed in
         a terminal) and finalize their trades rows with realized P&L
       - record an account snapshot when equity moved (the real equity curve)

On graceful shutdown the state returns to 'standby'. A crashed runner leaves
a stale heartbeat, which the portal reports honestly.

Works without broker credentials too — degrades to a plain status heartbeat.
"""

import asyncio
import datetime
import signal
import sys
import time

from . import pilot, vix
from .alerts import BrokerWatch, restart_message
from .watchdog import LoopWatchdog
from .analysis import TrendAnalyzer
from .news import NewsIngestor
from .news.calendar import EconCalendar
from .broker.metaapi_client import BrokerError, MetaApiBroker
from .credentials import POLL_EVERY_S as CREDENTIAL_POLL_S, CredentialDesk
from .report import send
from .storage.supabase_client import SupabaseClient, SupabaseError

# Consecutive failing broker cycles before the connection is dropped and
# rebuilt through the start-up path (an undeployed MetaApi account needs a
# fresh deploy + connect). Dropped in-process rather than by exiting for a
# systemd respawn: a respawn would reset the outage clock in BrokerWatch and
# send a second "down" email for the same incident.
BROKER_ERRS_BEFORE_RECONNECT = 20
RECONNECT_EVERY_S = 120       # while there is no broker: retry this often...
RECONNECT_MAX_S = 900         # ...backing off to this, so a long outage is quiet
# A trade attempt runs OUTSIDE the 120s guard around _broker_work. One hung
# broker call there froze the whole runner at 18:00 UTC on 2026-10-27 - no
# log line, no heartbeat for 17h, no respawn (systemd only restarts a dead
# process). Each attempt now has its own ceiling, and three in a row stand
# the runner down for a clean respawn. watchdog.py is the backstop for a call
# that ignores cancellation.
STEP_TIMEOUT_S = 90
STEP_STRIKES_BEFORE_RESPAWN = 3


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class Runner:
    def __init__(self, supabase: SupabaseClient, settings: dict, interval_seconds: int = 15):
        self._supabase = supabase
        self._settings = settings
        self._interval = max(5, int(interval_seconds))
        self._stopping = False
        self._broker = None
        self._last_equity = None
        self._analyzer = TrendAnalyzer(supabase)
        self._news = NewsIngestor(supabase)
        self._calendar = EconCalendar(supabase)
        self._news_ok = False
        self._cycle = 0
        self._pilot_extensions = {}   # ref → last horizon-multiple logged
        # Periodic work is scheduled by wall-clock, not cycle count — cycles
        # stretch well past the interval when broker calls run slow. The two
        # learning passes are seeded so they first fire a full period into
        # the run instead of on every restart.
        now = time.monotonic()
        self._last_due = {"self_tune": now, "learn": now, "reconnect": now}
        self._broker_strikes = 0
        self._broker_errs = 0
        self._step_strikes = 0
        self._respawn = False
        self._loop = None
        self._watchdog = LoopWatchdog(on_wedge=self._tell_wedged,
                                      diagnose=self._dump_tasks)
        self._watch = BrokerWatch()
        cfg = settings.get("metaapi") or {}
        self._has_broker_creds = bool(cfg.get("token") and cfg.get("account_id"))
        self._reconnect_wait = RECONNECT_EVERY_S
        self._desk = CredentialDesk(supabase, settings)

    def _process_credentials(self) -> None:
        """A MetaApi key pasted in the portal. Runs whether or not the broker
        is up - an expired key is exactly when the broker is down."""
        if not self._due("credentials", CREDENTIAL_POLL_S):
            return
        try:
            applied = self._desk.process(broker_up=self._broker is not None)
        except Exception as e:
            # Never let the key desk take the heartbeat down with it.
            print(f"  credential desk error: {type(e).__name__}: {e}")
            return
        if applied is None:
            return
        # The desk has already put the key into self._settings (same dict).
        cfg = self._settings.get("metaapi") or {}
        self._has_broker_creds = bool(cfg.get("token") and cfg.get("account_id"))
        if self._broker is None:
            # Skip the backoff: someone just fixed the cause. _due() treats
            # None as "never ran", so the reconnect fires this cycle.
            self._reconnect_wait = RECONNECT_EVERY_S
            self._last_due["reconnect"] = None

    def _due(self, name: str, seconds: float) -> bool:
        now = time.monotonic()
        last = self._last_due.get(name)
        if last is None or now - last >= seconds:
            self._last_due[name] = now
            return True
        return False

    def _handle_stop(self, _signum, _frame):
        self._stopping = True

    async def _connect_broker(self):
        metaapi_cfg = self._settings.get("metaapi", {})
        if not metaapi_cfg.get("token") or not metaapi_cfg.get("account_id"):
            print("no broker credentials — running as status heartbeat only")
            return
        try:
            self._broker = MetaApiBroker(metaapi_cfg["token"], metaapi_cfg["account_id"])
            info = await self._broker.connect()
            print(f"broker connected: {info.get('login')}@{info.get('server')} "
                  f"{info.get('currency')} equity={info.get('equity'):,.2f}")
            await self._notify(self._watch.ok())
        except Exception as e:
            # Any type, not just BrokerError: the SDK raises its own
            # (ForbiddenException when MetaApi credits run out) and an uncaught
            # one here crash-looped the runner ~2,800 times on 2026-10-27 with
            # no heartbeat and no email. Degrade instead; run() retries.
            detail = f"{type(e).__name__}: {e}"
            print(f"broker unavailable ({detail}) — running as status heartbeat "
                  f"only, will retry every {RECONNECT_EVERY_S}s")
            self._broker = None
            await self._notify(self._watch.fail(detail))

    async def _reconnect(self) -> None:
        """Retry the start-up connect while there is no broker, with a hard
        timeout (a wedged SDK call must never freeze the heartbeat) and a
        backoff so a days-long outage retries quietly."""
        try:
            await asyncio.wait_for(self._connect_broker(), timeout=120)
        except (asyncio.TimeoutError, TimeoutError):
            print("  broker reconnect timed out")
            self._broker = None
            await self._notify(self._watch.fail("broker reconnect timed out"))
        if self._broker is None:
            self._reconnect_wait = min(self._reconnect_wait * 2, RECONNECT_MAX_S)
        else:
            self._reconnect_wait = RECONNECT_EVERY_S

    async def _notify(self, message) -> None:
        """Send an alert from alerts.BrokerWatch (None = nothing to say).

        Off the event loop (blocking urllib), and SystemExit is caught on
        purpose: report.send() signals a missing key or a Resend rejection by
        SystemExit, which `except Exception` does not catch - a failed email
        must never take the runner down.
        """
        if not message:
            return
        subject, html = message
        try:
            await asyncio.to_thread(send, self._settings, subject, html)
            print(f"  alert sent: {subject}")
        except (Exception, SystemExit) as e:
            print(f"  ALERT NOT SENT ({subject}): {e}")

    def _beat_status(self) -> tuple[str, dict]:
        rules = self._supabase.select_one("risk_settings", {"id": 1}) or {}
        state = "paused" if rules.get("kill_switch") else "running"
        # Run window: outside [run_start, run_end] no NEW trades happen and
        # the beacon reads "scheduled"; open positions are still managed.
        if state == "running":
            now_dt = datetime.datetime.now(datetime.timezone.utc)
            def _ts(v):
                return (datetime.datetime.fromisoformat(
                    v.replace("Z", "+00:00")) if v else None)
            start, end = _ts(rules.get("run_start")), _ts(rules.get("run_end"))
            if (start and now_dt < start) or (end and now_dt > end):
                state = "scheduled"
                rules["_schedule_off"] = True
            # Day banked (hard close) or the target merely reached (soft
            # stop): either way no NEW trade opens, so the beacon reads
            # "scheduled" for the rest of the UTC day. Open positions are
            # still managed — that is the whole point of the soft stop.
            if state == "running" and now_dt.date().isoformat() in (
                    str(rules.get("day_banked_on") or ""),
                    str(rules.get("day_soft_on") or "")):
                state = "scheduled"
                rules["_schedule_off"] = True
            # "Only during the open": US cash session, DST-aware.
            if state == "running" and rules.get("session_only"):
                import zoneinfo
                ny = now_dt.astimezone(zoneinfo.ZoneInfo("America/New_York"))
                in_session = (ny.weekday() < 5
                              and (ny.hour, ny.minute) >= (9, 30)
                              and ny.hour < 16)
                if not in_session:
                    state = "scheduled"
                    rules["_schedule_off"] = True
        now = _utc_now()
        self._supabase.update("bot_status", {"id": 1}, {
            "state": state,
            "last_heartbeat": now,
            "updated_at": now,
            # "An object exists" is not "connected": the old flag stayed True
            # through an outage because nothing cleared it.
            "broker_connected": self._broker is not None and not self._watch.failing,
            "news_feed_connected": self._news_ok,
        })
        return state, rules

    async def _sync_positions(self) -> None:
        open_rows = self._supabase.select(
            "trades", {"closed_at": None}, "ref,opened_at,instrument,entry,sl,tp"
        ) or []
        if not open_rows:
            return

        broker_positions = {str(p.get("id")): p for p in await self._broker.positions()}

        for row in open_rows:
            ref = str(row["ref"])
            position = broker_positions.get(ref)
            if position is not None:
                # Still open: refresh floating P&L so the portal is live,
                # plus dollar estimates for the exits — derived from the
                # position's own live dollar-per-point, so they're exact.
                update = {"pnl": position.get("profit")}
                try:
                    entry = float(row.get("entry") or 0)
                    current = float(position.get("currentPrice") or 0)
                    profit = float(position.get("profit") or 0)
                    if entry and current and abs(current - entry) > 1e-6:
                        rate = profit / (current - entry)
                        if 0 < abs(rate) < 1e6:
                            if row.get("tp"):
                                update["est_tp_usd"] = round(
                                    rate * (float(row["tp"]) - entry), 2)
                            if row.get("sl"):
                                update["est_sl_usd"] = round(
                                    rate * (float(row["sl"]) - entry), 2)
                except (TypeError, ValueError, ZeroDivisionError):
                    pass
                self._supabase.update("trades", {"ref": ref}, update)
                continue

            # Gone at the broker: SL/TP hit or closed in a terminal — finalize
            deal = await self._broker.closing_deal(ref)
            now = _utc_now()
            hold_hours = None
            try:
                opened = datetime.datetime.fromisoformat(
                    row["opened_at"].replace("Z", "+00:00"))
                hold_hours = round(
                    (datetime.datetime.now(datetime.timezone.utc) - opened)
                    .total_seconds() / 3600, 2)
            except (KeyError, ValueError):
                pass
            self._supabase.update("trades", {"ref": ref}, {
                "exit": deal.get("price"),
                "pnl": deal.get("profit"),
                "closed_at": now,
                "hold_hours": hold_hours,
            })
            self._supabase.insert("decisions", {
                "instrument": row.get("instrument", "?"),
                "action": "close",
                "detail": f"BROKER-SIDE EXIT (SL/TP or terminal close): position {ref}, "
                          f"realized {deal.get('profit')}",
            })
            print(f"  finalized broker-side exit: {ref} pnl={deal.get('profit')}")

    # The horizon is an estimate, not a guillotine: at expiry the bot may
    # extend a trade while its live conviction still backs the direction.
    EXTEND_MIN_CONVICTION = 0.30   # |brain score| in trade direction to extend
    MAX_LIFETIME_FACTOR = 1.0      # extensions OFF: the horizon is final (user, 2026-08-15)
    # Profit protection arms once a trade peaks past this fraction of its
    # target. 0.40 proved too loose — a +0.38% swell (+$50 at 10×) walked
    # away un-banked on 2026-08-11. At 0.20 (0.3% of price on a 1.5%
    # target) real money locks in early.
    PROTECT_TRIGGER = 0.20
    # Point-based exits shrank the target from 1.5% to ~0.03% (18pts on a
    # 53,000 Dow), so every rule expressed as a FRACTION of the target
    # collapsed into the noise band and started firing within seconds:
    # "profit protect" closed trades that had peaked +0.007% and one of
    # them at a realized loss, and "flip cut" killed a Dow short 11 minutes
    # in, 1.3 points against, on a brain score that had merely wobbled
    # (2026-09-07/08 record). These three floors give a trade room to
    # breathe without removing any rule.
    MIN_AGE_FRAC = 0.05          # nothing rule-driven closes in the first 5% of H
    PROTECT_TAKE_TRIGGER = 0.50  # retrace-exit arms only past half the target
    FLIP_CUT_MIN_AGE = 0.25      # a flipped conviction gets no say until 25% in

    async def _manage_pilot_trades(self, rules: dict) -> None:
        """Time-decay exits: profit AND elapsed time decide together.
        For each open signal trade, with horizon H, target T% and stop S%:
          1. past 50% of H and holding ≥ half the target → take the profit
             (time spent erodes how much patience a gain deserves)
          2. past 75% of H and losing ≥ half the stop → cut it
             (a losing thesis doesn't earn the full horizon)
          3. past 100% of H → consult the live brain: conviction still in the
             trade's direction (≥ EXTEND_MIN_CONVICTION) grants an extension,
             logged as a 'hold' decision; faded conviction closes it
          4. past MAX_LIFETIME_FACTOR × H → close regardless
        Broker-side SL/TP still guard the extremes in between cycles."""
        # The manager's exits were never backtested, and they closed 39 of
        # 41 live trades long before the 720m horizon - which is why the
        # sweep's config had never actually run. With this off, the
        # broker-side stop/target and the horizon are the only exits, so
        # what is measured is what the sweep scored.
        # manager_exits=false switches off the DISCRETIONARY exits - velocity
        # take, profit protect, flip cut, time-decay - so they cannot
        # interfere with a horizon test. It must NOT switch off the horizon
        # itself: that is a property of the trade, not a discretionary
        # opinion about it. Disabling both left a 720m trade open for 14.6
        # hours on 2026-09-17 with nothing to close it but the broker's
        # stop or target.
        discretionary = bool(rules.get("manager_exits", True))
        rows = self._supabase.select(
            "trades",
            {"closed_at": None, "origin": "bot"},
            "ref,instrument,side,entry,opened_at,peak_pct,sl,tp") or []
        if not rows:
            return

        horizon_min = int(self._analyzer._settings()["horizon_minutes"])
        tp_pct = float(rules.get("default_tp_pct") or 0.75)
        sl_pct = float(rules.get("default_sl_pct") or 0.5)
        positions = {str(p.get("id")): p for p in await self._broker.positions()}
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        brain_rows = self._supabase.select("brain_state", columns="symbol,score") or []
        brain_scores = {r["symbol"]: float(r["score"]) for r in brain_rows}

        for row in rows:
            ref = str(row["ref"])
            position = positions.get(ref)
            if position is None:
                continue  # broker-side exit — _sync_positions finalizes it

            try:
                opened = datetime.datetime.fromisoformat(
                    row["opened_at"].replace("Z", "+00:00"))
            except (KeyError, ValueError):
                continue
            elapsed_frac = (now_dt - opened).total_seconds() / (horizon_min * 60)

            entry = float(row["entry"])
            current = float(position.get("currentPrice") or entry)
            direction = 1 if row["side"] == "long" else -1
            profit_pct = (current - entry) / entry * 100 * direction
            # Rule thresholds scale to THIS trade's actual exits (point-based
            # targets make the global percents wrong by 20-30x on the S&P).
            row_tp, row_sl = row.get("tp"), row.get("sl")
            tp_pct_r = (abs(float(row_tp) - entry) / entry * 100) if row_tp else tp_pct
            sl_pct_r = (abs(float(row_sl) - entry) / entry * 100) if row_sl else sl_pct
            conviction = brain_scores.get(row["instrument"])
            direction_score = (conviction or 0) * direction

            # Peak tracking: remember the best this trade has been.
            peak = max(float(row.get("peak_pct") or 0), profit_pct)
            if peak > float(row.get("peak_pct") or 0) + 0.005:
                self._supabase.update("trades", {"ref": ref},
                                      {"peak_pct": round(peak, 4)})

            # Breakeven lock (broker-side): once meaningfully in profit,
            # the stop moves to entry — a winner can no longer become a
            # loser even if the bot itself goes dark.
            if discretionary and peak >= self.PROTECT_TRIGGER * tp_pct_r:
                be = round(entry * (1 + direction * 0.0002), 2)
                cur_sl = position.get("stopLoss")
                needs_lock = (cur_sl is None
                              or (direction == 1 and float(cur_sl) < be)
                              or (direction == -1 and float(cur_sl) > be))
                if needs_lock:
                    try:
                        await self._broker.modify_position(ref, stop_loss=be)
                        self._supabase.insert("decisions", {
                            "instrument": row.get("instrument", "?"),
                            "action": "hold",
                            "detail": (f"PROFIT LOCK: peaked {peak:+.3f}% — "
                                       f"stop moved to breakeven; this winner "
                                       f"can no longer become a loser"),
                        })
                        print(f"  PROFIT LOCK {ref}: SL → breakeven ({be})")
                    except Exception as e:
                        print(f"  profit lock failed for {ref}: {e}")

            verdict = None
            if not discretionary:
                # Horizon only. Nothing else may close this trade.
                if elapsed_frac >= 1.0:
                    verdict = (f"horizon reached ({horizon_min}m) at "
                               f"{profit_pct:+.3f}% — discretionary exits are "
                               f"off, so the horizon is the exit")
                if not verdict:
                    continue
            # Protect rules run before the time-decay clock: profit is
            # grabbed when offered, dead theses are cut at the smaller loss.
            # Velocity take (from the human's graded instinct, 2026-08-12):
            # target-pace profit arriving in under half the horizon is a
            # gift — bank it rather than hold for the last quarter.
            if (self.MIN_AGE_FRAC <= elapsed_frac < 0.5
                    and profit_pct >= 0.50 * tp_pct_r):
                verdict = (f"velocity take: {profit_pct:+.3f}% "
                           f"(≥50% of target) in only {elapsed_frac:.0%} of "
                           f"the horizon — profit-to-time too good to hold")
            elif (peak >= self.PROTECT_TAKE_TRIGGER * tp_pct_r
                  and 0 < profit_pct <= peak * 0.65):
                verdict = (f"profit protect: peaked {peak:+.3f}%, now "
                           f"{profit_pct:+.3f}% — banking it before the "
                           f"round-trip")
            elif (profit_pct < 0 and conviction is not None
                  and elapsed_frac >= self.FLIP_CUT_MIN_AGE
                  and direction_score <= -self.EXTEND_MIN_CONVICTION):
                verdict = (f"flip cut: {profit_pct:+.3f}% and conviction "
                           f"flipped to {direction_score:+.2f} against the "
                           f"trade — accepting the smaller loss now")
            elif elapsed_frac >= self.MAX_LIFETIME_FACTOR:
                verdict = (f"lifetime cap ({self.MAX_LIFETIME_FACTOR:.0f}× horizon) "
                           f"reached at {profit_pct:+.3f}%")
            elif elapsed_frac >= 1.0:
                if conviction is not None and direction_score >= self.EXTEND_MIN_CONVICTION:
                    # The estimate is overruled: belief holds, trade lives on.
                    multiple = int(elapsed_frac)
                    if self._pilot_extensions.get(ref) != multiple:
                        self._pilot_extensions[ref] = multiple
                        self._supabase.insert("decisions", {
                            "instrument": row.get("instrument", "?"),
                            "action": "hold",
                            "detail": (f"PILOT extension: horizon reached at "
                                       f"{profit_pct:+.3f}% but conviction still "
                                       f"{direction_score:+.2f} in the trade's "
                                       f"direction — letting it run "
                                       f"({elapsed_frac:.1f}× of max "
                                       f"{self.MAX_LIFETIME_FACTOR:.0f}×)"),
                        })
                        print(f"  PILOT extension {ref}: conviction holds "
                              f"({direction_score:+.2f}), {elapsed_frac:.1f}× horizon")
                    continue
                verdict = (f"horizon expired ({horizon_min}m) at {profit_pct:+.3f}%, "
                           f"conviction faded ({(conviction or 0):+.2f})")
            elif elapsed_frac >= 0.75 and profit_pct <= -(sl_pct_r / 2):
                verdict = (f"time-decay cut: {elapsed_frac:.0%} of horizon gone, "
                           f"{profit_pct:+.3f}% ≤ half the stop")
            elif elapsed_frac >= 0.5 and profit_pct >= (tp_pct_r / 2):
                verdict = (f"time-decay take: {elapsed_frac:.0%} of horizon gone, "
                           f"{profit_pct:+.3f}% ≥ half the target")
            if not verdict:
                continue

            try:
                await self._broker.close_position(ref)
            except Exception as e:
                print(f"  pilot exit failed for {ref}: {e}")
                continue
            deal = await self._broker.closing_deal(ref)
            hold_hours = round((now_dt - opened).total_seconds() / 3600, 2)
            self._supabase.update("trades", {"ref": ref}, {
                "exit": deal.get("price"),
                "pnl": deal.get("profit"),
                "closed_at": _utc_now(),
                "hold_hours": hold_hours,
            })
            self._supabase.insert("decisions", {
                "instrument": row.get("instrument", "?"),
                "action": "close",
                "detail": f"PILOT exit — {verdict}; realized {deal.get('profit')}",
            })
            # Every rule-driven exit is itself a prediction ("the favorable
            # move is over") — grade it like one, so each exit rule accrues
            # its own scoreboard and keeps its place on evidence.
            rule_slug = verdict.split(":")[0].strip().replace(" ", "-")
            self._supabase.insert("signals", {
                "source": "exit-rule",
                "kind": "exit_rule",
                "headline": (f"{rule_slug} exited the {row['side']} "
                             f"{row['instrument']} at {profit_pct:+.3f}% — "
                             f"grading whether leaving was right"),
                "instruments": [row["instrument"]],
                "score": -0.5 * direction,
                "horizon_minutes": horizon_min,
                "raw": {"rule": rule_slug, "ref": ref},
            })
            self._pilot_extensions.pop(ref, None)
            print(f"  PILOT exit {ref}: {verdict} → pnl={deal.get('profit')}")

    async def _try_pilot(self, rules: dict, signal_dict: dict) -> None:
        """Pilot attempt with the failure LOGGED — a broker rejection must
        be visible in the portal, not buried in a terminal log."""
        symbol = signal_dict.get("symbol", "?")
        try:
            await asyncio.wait_for(
                pilot.consider(self._broker, self._supabase, rules, signal_dict),
                timeout=STEP_TIMEOUT_S)
            self._step_strikes = 0
        except (asyncio.TimeoutError, TimeoutError):
            self._step_strikes += 1
            print(f"  pilot attempt ({symbol}) timed out after {STEP_TIMEOUT_S}s "
                  f"({self._step_strikes}/{STEP_STRIKES_BEFORE_RESPAWN}) - the "
                  f"order may or may not have reached the broker")
            try:
                pilot.log_skip_once(
                    self._supabase, symbol,
                    (f"PILOT attempt timed out after {STEP_TIMEOUT_S}s at the "
                     f"broker - the order may or may not have been placed; "
                     f"check the broker's open positions"))
            except SupabaseError:
                pass
            if self._step_strikes >= STEP_STRIKES_BEFORE_RESPAWN:
                self._respawn = True
        except Exception as e:
            print(f"  pilot error ({symbol}): {e}")
            try:
                pilot.log_skip_once(
                    self._supabase, symbol,
                    (f"PILOT attempt failed at the broker: {str(e)[:220]} "
                     f"— will retry while conviction holds"))
            except SupabaseError:
                pass

    def _tell_wedged(self, age_s: float) -> None:
        """Watchdog thread: email that the loop stalled. Blocking send is
        fine here - this is not the event loop, which is the stuck part."""
        mins = max(1, round(age_s / 60))
        subject, html = restart_message(
            f"argus's main loop made no progress for {mins} minutes.")
        send(self._settings, subject, html)
        print(f"  alert sent: {subject}", flush=True)

    def _dump_tasks(self, _age_s: float) -> None:
        """Watchdog thread: print where every pending task is waiting, so the
        next hang names the call that caused it."""
        if self._loop is None:
            return
        for task in asyncio.all_tasks(self._loop):
            print(f"WATCHDOG: pending task {task.get_name()}", flush=True)
            task.print_stack(file=sys.stdout)
        sys.stdout.flush()

    async def _standing_conviction_pass(self, rules: dict) -> None:
        # In learn mode the retry gate opens down to the SCOUT band — this
        # pass is the main trade trigger, and filtering it at the money bar
        # starved the scout tier of its volume (0 scouts on 2026-08-14).
        min_score = float(rules.get("pilot_min_score") or 0.5)
        if (rules.get("guard_mode") or "learn") == "learn":
            min_score = min(min_score, pilot.SCOUT_MIN_SCORE)
        open_rows = self._supabase.select(
            "trades", {"closed_at": None, "origin": "bot"}, "instrument") or []
        held = {r["instrument"] for r in open_rows}
        brains = self._supabase.select(
            "brain_state", columns="symbol,score,summary,indicators") or []
        for b in brains:
            symbol, score = b["symbol"], float(b["score"])
            if symbol in held or abs(score) < min_score:
                continue
            if symbol not in (rules.get("instruments") or [symbol]):
                continue
            print(f"  standing conviction {symbol}: {score:+.2f} — re-considering")
            await self._try_pilot(rules, {
                "id": None, "symbol": symbol, "score": score,
                "summary": b.get("summary") or "standing conviction",
                "indicators": b.get("indicators") or {},
            })

    async def _process_commands(self, rules: dict) -> None:
        """Portal-filed orders (the command queue): execute and answer."""
        rows = self._supabase.select(
            "commands", {"status": "pending"},
            "id,kind,instrument,side,payload", order="at.asc", limit=5) or []
        for command in rows:
            status, result = "rejected", f"unknown command kind {command.get('kind')}"
            payload = command.get("payload") or {}
            try:
                if command["kind"] == "modify_position":
                    ref = str(payload.get("ref"))
                    await self._broker.modify_position(
                        ref,
                        stop_loss=payload.get("sl"),
                        take_profit=payload.get("tp"))
                    self._supabase.update("trades", {"ref": ref}, {
                        "sl": payload.get("sl"), "tp": payload.get("tp")})
                    self._supabase.insert("decisions", {
                        "instrument": command["instrument"], "action": "hold",
                        "detail": (f"HUMAN RETUNE: position {ref} exits moved to "
                                   f"SL {payload.get('sl')} / TP {payload.get('tp')}")})
                    status, result = "done", f"exits updated on {ref}"
                elif command["kind"] == "close_position":
                    ref = str(payload.get("ref"))
                    await self._broker.close_position(ref)
                    deal = await self._broker.closing_deal(ref)
                    trow = self._supabase.select_one(
                        "trades", {"ref": ref}, "opened_at") or {}
                    hold_hours = None
                    if trow.get("opened_at"):
                        opened = datetime.datetime.fromisoformat(
                            trow["opened_at"].replace("Z", "+00:00"))
                        hold_hours = round(
                            (datetime.datetime.now(datetime.timezone.utc)
                             - opened).total_seconds() / 3600, 2)
                    self._supabase.update("trades", {"ref": ref}, {
                        "exit": deal.get("price"), "pnl": deal.get("profit"),
                        "closed_at": _utc_now(), "hold_hours": hold_hours})
                    self._supabase.insert("decisions", {
                        "instrument": command["instrument"], "action": "close",
                        "detail": (f"HUMAN CLOSE: position {ref} closed from the "
                                   f"portal; realized {deal.get('profit')}")})
                    # The lesson: a human close is a prediction ("this trade's
                    # future is bad") — log it as a gradeable signal so
                    # reality marks the human's call like any other.
                    trade_row = self._supabase.select_one(
                        "trades", {"ref": ref}, "side,instrument") or {}
                    was_long = trade_row.get("side") == "long"
                    horizon = int(self._analyzer._settings()["horizon_minutes"])
                    self._supabase.insert("signals", {
                        "source": "human",
                        "kind": "human_exit",
                        "headline": (f"human closed the {trade_row.get('side')} "
                                     f"{command['instrument']} — implicit call: "
                                     f"price goes {'down' if was_long else 'up'} "
                                     f"from here"),
                        "instruments": [command["instrument"]],
                        "score": -0.5 if was_long else 0.5,
                        "horizon_minutes": horizon,
                        "raw": {"ref": ref},   # lets the portal attach the why
                    })
                    status, result = "done", f"closed {ref} at {deal.get('profit')}"
                elif command["kind"] == "open_override":
                    brain = self._supabase.select_one(
                        "brain_state", {"symbol": command["instrument"]}, "score")
                    score = float(brain["score"]) if brain else None
                    side = command.get("side") or ("long" if (score or 0) >= 0 else "short")
                    status, result = await pilot.execute_override(
                        self._broker, self._supabase, rules,
                        command["instrument"], side, score)
            except Exception as e:
                status, result = "rejected", f"error: {e}"
            self._supabase.update("commands", {"id": command["id"]}, {
                "status": status, "result": result, "processed_at": _utc_now(),
            })
            print(f"  command #{command['id']} {command['kind']} "
                  f"{command['instrument']}: {status} — {result}")

    async def _snapshot_if_moved(self) -> None:
        info = await self._broker.account_information()
        equity = float(info.get("equity", 0))
        if self._last_equity is not None and abs(equity - self._last_equity) < 0.01:
            return
        self._last_equity = equity
        self._supabase.insert("account_snapshots", {
            "currency": info.get("currency"),
            "balance": info.get("balance"),
            "equity": equity,
            "margin_used": info.get("margin", 0),
            "open_pnl": round(equity - float(info.get("balance", 0)), 2),
            "today_pnl": 0,
            "broker": f"{info.get('broker', '?')} ({info.get('server', '?')}, demo via MetaApi)",
        })

    async def _collect_candles(self, instruments: list) -> None:
        """Record the latest 1-minute candle per watched instrument — the
        market knowledge base that Stage 3 backtests and Stage 4 technical
        signals train on. Duplicates (same symbol/timeframe/minute) are
        skipped by the unique constraint."""
        rows = []
        for symbol in instruments:
            try:
                # Last two 1m candles: the closed one plus the forming one
                # (the forming one gets overwritten-by-skip until it closes).
                candles = await self._broker.recent_candles(symbol, "1m", 2)
                for candle in candles or []:
                    time_value = candle.get("time")
                    if hasattr(time_value, "isoformat"):
                        time_value = time_value.isoformat()
                    rows.append({
                        "symbol": symbol,
                        "timeframe": "1m",
                        "time": time_value,
                        "open": candle.get("open"),
                        "high": candle.get("high"),
                        "low": candle.get("low"),
                        "close": candle.get("close"),
                        "tick_volume": candle.get("tickVolume"),
                    })
            except Exception as e:  # SDK raises its own exception types
                print(f"  candle {symbol}: {e}")
        if rows:
            self._supabase.insert("market_candles", rows,
                                  on_conflict="symbol,timeframe,time")

    def _learn_from_closes(self) -> None:
        """Bank every closed bot trade's P&L against the chart setup it was
        taken in. Whatever closed the trade — take, cut, cap, SL/TP at the
        broker — the playbook records the setup's result exactly once."""
        rows = self._supabase.select(
            "trades",
            {"origin": "bot", "closed_at": "not.is.null",
             "learned_at": None, "setup_key": "not.is.null"},
            "id,setup_key,side,pnl", limit=20) or []
        for row in rows:
            key = row["setup_key"]
            pnl = float(row.get("pnl") or 0)
            book = self._supabase.select_one("playbook", {"setup_key": key})
            if book is None:
                side = row.get("side") or key.split("|")[0]
                trend = "up" if "trend-up" in key else "down"
                structure = key.split("|")[-1].replace("-", " ")
                description = f"{side} while trend {trend}, {structure}"
                book = {"setup_key": key, "description": description,
                        "trades": 0, "wins": 0, "total_pnl": 0}
            trades = int(book["trades"]) + 1
            wins = int(book["wins"]) + (1 if pnl > 0 else 0)
            total_pnl = round(float(book["total_pnl"]) + pnl, 2)
            self._supabase.insert("playbook", {
                "setup_key": key,
                "description": book["description"],
                "trades": trades,
                "wins": wins,
                "total_pnl": total_pnl,
                "updated_at": _utc_now(),
            }, on_conflict="setup_key", merge=True)
            self._supabase.update("trades", {"id": row["id"]}, {
                "learned_at": _utc_now(),
            })
            print(f"  PLAYBOOK: '{book['description']}' now "
                  f"{wins}W/{trades - wins}L, pnl {total_pnl:+.2f}")

    def _pulse(self) -> None:
        """Touch just the heartbeat — cheap enough to call mid-cycle so a
        long broker stretch never reads as a dead bot."""
        self._supabase.update("bot_status", {"id": 1},
                              {"last_heartbeat": _utc_now()})

    # ── The Day Guard: the day's P&L gets the same protection a trade does ──
    # A day that peaked at least this much gets banked once it decays to
    # DAY_BANK_KEEP of the peak. Raised 50 -> 150 on 2026-09-28: this band
    # only runs in 'prove' mode, and the move to ~10 trades/day put it in
    # the way. At R41-93 risk a ticket, an R50 peak is one good trade, so
    # the old trigger would have banked most days after three or four and
    # made the target rate unreachable. R150 is a genuinely green day.
    DAY_BANK_TRIGGER = 150.0
    DAY_BANK_KEEP = 0.5

    async def _day_guard(self, rules: dict) -> None:
        mode = rules.get("guard_mode") or "learn"
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        # learn mode: a tripped guard costs a 2h cooldown, never the day.
        # It lives in the DB — it used to live on self, and launchd respawns
        # the runner constantly, so a restart forgot it and the guard
        # re-fired (twice on 2026-09-09).
        until = rules.get("cooldown_until") or getattr(self, "_day_lock_until", None)
        if isinstance(until, str):
            try:
                until = datetime.datetime.fromisoformat(until.replace("Z", "+00:00"))
            except ValueError:
                until = None
        if until and now_dt < until:
            rules["_schedule_off"] = True
            return
        today = now_dt.date()
        if mode == "prove" and getattr(self, "_day_locked", None) == today:
            rules["_schedule_off"] = True
            return
        # A banked day stays banked until 00:00 UTC. This one lives in the
        # DB, not in memory: the runner respawns often, and a target hit
        # must not be forgotten by a restart.
        if str(rules.get("day_banked_on") or "") == today.isoformat():
            rules["_schedule_off"] = True
            return
        day_start = f"{today.isoformat()}T00:00:00+00:00"
        first = self._supabase.select("account_snapshots",
            {"at": f"gte.{day_start}"}, "equity", order="at.asc", limit=1) or []
        peak = self._supabase.select("account_snapshots",
            {"at": f"gte.{day_start}"}, "equity", order="equity.desc", limit=1) or []
        if not first or not peak:
            return
        info = await self._broker.account_information()
        base = float(first[0]["equity"])
        day_pnl = float(info.get("equity", base)) - base
        day_peak = float(peak[0]["equity"]) - base

        # ── The account brake ────────────────────────────────────────
        # Every other guard resets at 00:00 UTC, so a -R500 day was
        # permitted every day, forever: +401, -509, -471 took R1,317 off
        # the peak in three sessions with each day "protected". This one
        # measures peak-to-trough on the account and does not reset.
        equity_now = float(info.get("equity", base))
        peak_eq = max(float(rules.get("equity_peak") or 0), equity_now)
        if peak_eq > float(rules.get("equity_peak") or 0):
            self._supabase.update("risk_settings", {"id": 1},
                                  {"equity_peak": round(peak_eq, 2)})
        dd_pct = float(rules.get("max_drawdown_pct") or 0)
        if dd_pct and peak_eq:
            drawdown = (peak_eq - equity_now) / peak_eq * 100
            if drawdown >= dd_pct:
                rules["_schedule_off"] = True
                rules["_drawdown_halt"] = (
                    f"account drawdown {drawdown:.1f}% from peak "
                    f"{peak_eq:,.0f} (limit {dd_pct:.1f}%)")

        max_loss = float(rules.get("max_daily_loss") or 0)
        target = float(rules.get("daily_target") or 0)
        stretch = float(rules.get("daily_target_stretch") or 0)
        giveback = float(rules.get("target_giveback_pct") or 0)
        loss_pct = float(rules.get("target_loss_pct") or 0)
        # "The target was reached today" — arms the give-back band and keeps
        # new entries off, DB-backed so a restart can't forget it.
        reached = str(rules.get("day_soft_on") or "") == today.isoformat()
        if reached:
            rules["_schedule_off"] = True
        hard = target + stretch          # close everything here
        floor = target * (1 - giveback / 100)   # ...or here, once reached
        stop = -(target * loss_pct / 100)       # ...or here, on the way down

        tripped = None
        banked = False
        if rules.get("_drawdown_halt"):
            tripped = (f"ACCOUNT BRAKE: {rules['_drawdown_halt']} — this one "
                       f"does not reset at midnight; raise the limit or "
                       f"reset the peak to resume")
            banked = True
        elif target and day_pnl >= hard:
            tripped = (f"daily target{' + stretch' if stretch else ''}: day "
                       f"P&L {day_pnl:+.2f} reached +{hard:.0f} — "
                       f"banking the day")
            banked = True
        elif target and giveback and reached and day_pnl <= floor:
            tripped = (f"target give-back: reached +{target:.0f} today, "
                       f"decayed to {day_pnl:+.2f} — {giveback:.0f}% is all "
                       f"the day is allowed to hand back")
            banked = True
        elif target and loss_pct and day_pnl <= stop:
            tripped = (f"day loss floor: day P&L {day_pnl:+.2f} breached "
                       f"{stop:+.0f} ({loss_pct:.0f}% of the +{target:.0f} "
                       f"target) — standing down")
            banked = True
        elif target and stretch and day_pnl >= target:
            # Goal met, stretch band open: stop opening new trades and let
            # the open winners run for the extra. Not banked — the hard
            # close, the give-back and the floor all still apply.
            rules["_schedule_off"] = True
            if not reached:
                self._supabase.update("risk_settings", {"id": 1},
                                      {"day_soft_on": today.isoformat()})
                self._supabase.insert("decisions", {
                    "instrument": "ALL", "action": "hold",
                    "detail": (f"DAY TARGET reached: day P&L {day_pnl:+.2f} "
                               f"hit +{target:.0f}. No new entries; open "
                               f"trades run for the +{stretch:.0f} stretch "
                               f"(hard close +{hard:.0f}, give-back floor "
                               f"+{floor:.0f}).")})
                print(f"  DAY TARGET reached at {day_pnl:+.2f} — no new "
                      f"entries, coasting to +{hard:.0f}")
            return
        elif mode == "learn":
            # Tuition is fine; catastrophe is not. 3× the configured loss
            # is the floor, and it costs a cooldown, not the session.
            # An explicit target-relative floor OUTRANKS this: on
            # 2026-09-09 max_daily_loss was a stale 150 (USD, from the old
            # $100k account), so its 3× = -450 pre-empted the user's -500
            # day floor and turned "stand down" into "pause 2h and carry
            # on". An instruction beats a leftover constant.
            if target and loss_pct:
                pass
            elif max_loss and day_pnl <= -(max_loss * 3):
                tripped = (f"catastrophic floor (learn mode): day P&L "
                           f"{day_pnl:+.2f} breached -{max_loss * 3:.0f} — "
                           f"2h cooldown to stop a spiral, then back to school")
        else:
            if max_loss and day_pnl <= -max_loss:
                tripped = (f"max daily loss: day P&L {day_pnl:+.2f} breached "
                           f"-{max_loss:.0f}")
            elif (day_peak >= self.DAY_BANK_TRIGGER
                  and day_pnl <= day_peak * self.DAY_BANK_KEEP):
                tripped = (f"bank the day: peaked {day_peak:+.2f}, decayed to "
                           f"{day_pnl:+.2f} — a green day must not turn red")
        if not tripped:
            return

        open_rows = self._supabase.select(
            "trades", {"closed_at": None, "origin": "bot"},
            "ref,instrument,opened_at") or []
        for row in open_rows:
            ref = str(row["ref"])
            try:
                await self._broker.close_position(ref)
                deal = await self._broker.closing_deal(ref)
                opened = datetime.datetime.fromisoformat(
                    row["opened_at"].replace("Z", "+00:00"))
                self._supabase.update("trades", {"ref": ref}, {
                    "exit": deal.get("price"), "pnl": deal.get("profit"),
                    "closed_at": _utc_now(),
                    "hold_hours": round((datetime.datetime.now(
                        datetime.timezone.utc) - opened).total_seconds() / 3600, 2),
                    "close_reason": "day-guard"})
                print(f"  DAY GUARD closed {ref}: {deal.get('profit')}")
            except Exception as e:
                print(f"  day guard close failed for {ref}: {e}")
        if banked:
            self._day_locked = today
            self._supabase.update("risk_settings", {"id": 1},
                                  {"day_banked_on": today.isoformat(),
                                   "day_soft_on": None})
            stand_down = "until 00:00 UTC"
        elif mode == "learn":
            self._day_lock_until = now_dt + datetime.timedelta(hours=2)
            self._supabase.update("risk_settings", {"id": 1},
                {"cooldown_until": self._day_lock_until.isoformat()})
            stand_down = "2 hours"
        else:
            self._day_locked = today
            stand_down = "until 00:00 UTC"
        rules["_schedule_off"] = True
        self._supabase.insert("decisions", {
            "instrument": "ALL", "action": "close",
            "detail": (f"DAY GUARD ({mode}): {tripped}. Positions closed, "
                       f"standing down {stand_down}.")})
        print(f"  DAY GUARD tripped ({mode}): {tripped}")

    async def _broker_work(self, rules: dict, instruments: list) -> None:
        await self._sync_positions()
        await self._day_guard(rules)
        await self._manage_pilot_trades(rules)
        self._pulse()
        await self._process_commands(rules)
        await self._snapshot_if_moved()
        await self._collect_candles(instruments)

    async def run(self) -> None:
        signal.signal(signal.SIGINT, self._handle_stop)
        signal.signal(signal.SIGTERM, self._handle_stop)

        # Started before the first connect: that call has no timeout of its
        # own, and a hang there is the same silent freeze.
        self._loop = asyncio.get_running_loop()
        self._watchdog.pet()
        self._watchdog.start()
        await self._connect_broker()
        print(f"argus runner lit — cycle every {self._interval}s (Ctrl-C to stand down)")

        try:
            while not self._stopping:
                try:
                    self._watchdog.pet()
                    self._cycle += 1
                    cycle_start = time.monotonic()
                    state, rules = self._beat_status()
                    instruments = rules.get("instruments") or []
                    self._process_credentials()
                    if self._broker is not None:
                        # Hard timeout: a wedged SDK call must never freeze
                        # the watch (it silenced the heartbeat for 2.5h on
                        # 2026-08-06). Three strikes → exit; launchd
                        # respawns us with a fresh connection.
                        try:
                            await asyncio.wait_for(
                                self._broker_work(rules, instruments),
                                timeout=120)
                            self._broker_strikes = 0
                            self._broker_errs = 0
                            self._reconnect_wait = RECONNECT_EVERY_S
                            await self._notify(self._watch.ok())
                        except (asyncio.TimeoutError, TimeoutError):
                            self._broker_strikes += 1
                            print(f"  broker cycle timed out "
                                  f"({self._broker_strikes}/3)")
                            await self._notify(
                                self._watch.fail("broker cycle timed out"))
                            if self._broker_strikes >= 3:
                                print("  broker wedged — standing down for "
                                      "a clean respawn")
                                return
                        except SupabaseError:
                            raise   # a database blip is not a broker outage
                        except Exception as e:
                            # BrokerError or an SDK exception - e.g. the
                            # account was undeployed when MetaApi credits ran
                            # out. _snapshot_if_moved calls the broker every
                            # cycle, so a dead broker always lands here.
                            self._broker_errs += 1
                            await self._notify(self._watch.fail(
                                f"{type(e).__name__}: {e}"))
                            if self._broker_errs >= BROKER_ERRS_BEFORE_RECONNECT:
                                print("  broker failing — dropping the "
                                      "connection to redeploy and reconnect")
                                self._broker = None
                                self._broker_errs = 0
                            raise
                    elif (self._has_broker_creds
                          and self._due("reconnect", self._reconnect_wait)):
                        await self._reconnect()
                    # Economic calendar: refresh ~every 4h; the event guard
                    # is recomputed on analysis cycles so the pilot stands
                    # aside around high-impact releases.
                    if self._due("calendar", 4 * 3600):
                        try:
                            n = self._calendar.refresh()
                            print(f"  calendar: {n} USD events this week")
                        except Exception as e:
                            print(f"  calendar refresh failed: {e}")
                    # VIX/VXN regime: keep the 15m volatility-index tail
                    # current (~every 15 min) for the critic and the bands gate.
                    # Off the event loop: two Yahoo calls with a 60s timeout
                    # each would otherwise stall heartbeats for that long.
                    if self._due("vix", 900):
                        try:
                            await asyncio.to_thread(vix.refresh, self._supabase)
                        except Exception as e:
                            print(f"  vix refresh failed: {e}")
                    # Chart-trend analysis: form opinions (~1/min), grade
                    # predictions whose horizon has passed (~1/3min).
                    # Strong opinions may open PILOT trades (paper pilot —
                    # deliberate gate override, decision log 2026-08-06).
                    if self._due("analysis", 60):
                        rules["_event_guard"] = self._calendar.guard_text()
                        for symbol in instruments:
                            emitted = self._analyzer.maybe_emit(symbol)
                            if emitted and self._broker is not None:
                                await self._try_pilot(rules, emitted)
                            # Strategy 2: trend-filtered RSI pullback
                            pb = self._analyzer.maybe_emit_pullback(symbol)
                            if pb and self._broker is not None:
                                await self._try_pilot(rules, pb)
                            # Strategy 3: Bollinger band fade. Off unless
                            # risk_settings.bands_enabled (a missing column reads as off).
                            if rules.get("bands_enabled"):
                                bs = self._analyzer.maybe_emit_bands(symbol)
                                if bs and self._broker is not None:
                                    await self._try_pilot(rules, bs)
                    # Standing-conviction retry: a failed attempt (broker
                    # closed, timeout) must not wait out the signal cooldown
                    # while conviction stays above the bar. Every 15 min,
                    # any unpositioned symbol still over threshold gets
                    # re-considered from the live brain state.
                    if self._broker is not None and self._due("standing", 900):
                        await self._standing_conviction_pass(rules)
                    if self._respawn:
                        print("  trade attempts keep hanging at the broker — "
                              "standing down for a clean respawn")
                        await self._notify(restart_message(
                            f"{STEP_STRIKES_BEFORE_RESPAWN} trade attempts in "
                            f"a row hung at the broker."))
                        return
                    # Stage 2: news ingestion every ~3 minutes. Log + grade
                    # only — news earns a trading trigger via its record.
                    if self._due("news", 180):
                        try:
                            self._news.poll()
                            self._news_ok = True
                        except Exception as e:
                            self._news_ok = False
                            print(f"  news poll failed: {e}")

                    # The playbook learns from every closed bot trade.
                    if self._due("bank", 90):
                        self._learn_from_closes()

                    if self._due("grade", 120):
                        self._analyzer.grade_due()
                    # Self-calibration: every 30 minutes, if enabled
                    if self._due("self_tune", 1800):
                        self._analyzer.self_tune()
                    # Chart-analysis learning: hourly batch pass over the
                    # graded record.
                    if self._due("learn", 3600):
                        self._analyzer.learn_weights()
                    elapsed = time.monotonic() - cycle_start
                    slow = f"  (slow cycle {elapsed:.0f}s)" if elapsed > 45 else ""
                    print(f"  {_utc_now()}  state={state}{slow}")
                except (SupabaseError, BrokerError) as e:
                    print(f"  cycle error: {e}")
                except Exception as e:
                    # A transient SDK/network failure must never kill the
                    # watch — log it, keep the heartbeat, try next cycle.
                    # (launchd would respawn us, but a crash also wipes
                    # in-memory state like the extension tracker.)
                    print(f"  cycle error ({type(e).__name__}): {e}")
                self._watchdog.pet()
                for _ in range(self._interval * 4):
                    if self._stopping:
                        break
                    await asyncio.sleep(0.25)
        finally:
            self._watchdog.stop()
            try:
                now = _utc_now()
                self._supabase.update("bot_status", {"id": 1}, {
                    "state": "standby", "last_heartbeat": now, "updated_at": now,
                })
                print("runner stood down — state=standby")
            except SupabaseError as e:
                print(f"failed to stand down cleanly: {e}")
