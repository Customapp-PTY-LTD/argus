# Decision log

Every meaningful decision, newest first. Format: date, decision, reasoning, alternatives considered. Backtest results (good or bad) get logged here too - honesty is the point.

---

## 2026-10-12 - Trading resumed at the user's instruction; geometry re-derived twice; the host is the real defect

Trading was off from 2026-09-15 (no edge, three tests). The user restarted it
2026-10-02 having been shown the evidence, and asked for ~10 trades a day.

- **The 28-Sep retune lost R740.75 over 28 trades** (9W/19L, -R26.46/trade) at
  10 trades a day, against -R12.72/trade at one a day. 12 of 28 took a FULL
  stop = 43%, measured against a 2.7-6.4% random-entry baseline at the same
  levels: the entries are negatively selected, not unlucky. Stopped 2026-10-01
  with R74 of brake room left.
- **Geometry, corrected twice.** First I made stop and target SYMMETRIC, on the
  theory that a nearer stop is touched more often and cancels the 1:1.5 payoff.
  That was wrong twice over: measured at random entry the asymmetric version
  gives avgWin/avgLoss 0.93 and symmetric 0.87, and `risk >= reward` is a hard
  BLOCK in `_inverted_rr`, so it refused 23 trades over three days - zero
  tickets, nobody watching. Reverted 10-05 to sl = 1.5x current horizon noise,
  tp = 1.5x sl, which clears both the noise band and the R:R guard. The live
  0.50 win/loss ratio was never the exits; it is the entries.
- **Volatility drift silently disarms the book.** Stops sized on one day's
  noise fall inside the critic's 1.25x band a week later and every trade is
  refused. Any stop set here has a shelf life.
- **PLAYBOOK_MIN_TRADES 5 -> 12.** At 5, `long|trend-up|breakout-above-resistance`
  was banned on 0W/5L while its backtest ran 52/135 (38.5%) and POSITIVE
  (+0.34%). At a true 38.5% rate a 0-for-5 run comes up 8.8% of the time - that
  ban was noise holding a veto over 135 trades. Bans resting on real evidence
  (short|trend-down|mid-range, 3W/10L over 13 live) are unaffected.
- **8 years of simulation, and the gate still fails 4/4.** The broker is the
  wrong archive: Exness serves daily bars back only to 2022-08-01 and dense
  hourly from 2021, which is what the 2026-09-16 note mistook for a limit of
  the method. `scripts/fetch_index_history.py` pulls ^GSPC to 1970, ^NDX to
  1985, ^DJI to 1992; `gate --index` runs on them. Over 2018-10 to 2026-10,
  INCLUDING the 2020 crash and the 2022 bear market, all four pre-registered
  candidates fail and buy-and-hold beats every one by 2.4-3.7x. The September
  caveat that the sample held no drawdown is now answered: it holds two.
  Components over 81,481 observations and the permutation null (p=0.9535,
  286 of 300 shuffles beat the real result) agree - the composite is inverted,
  not weak.
- **News has never influenced a trade** and should not: 50.5% direction-correct
  over 93 graded signals, and inverted the same way (bullish news preceded
  -0.023%, bearish +0.063%).
- **Three bugs that made the system lie about itself.** The daily report ran at
  03:20 UTC and aggregated from 00:00 UTC the same day, so every email covered
  a dead overnight window and said "0 trades" however the day had gone - the
  plist's DST arithmetic was done for WITA on a SAST machine. Its Claude read
  had never once run: `veto_counts` is keyed by tuples and `json.dumps` refuses
  those, so every send landed in the except branch. Both fixed; the report now
  goes out Mon-Fri 21:20 UTC.
- **THE REAL DEFECT IS THE HOST.** The runner only lives while the MacBook is
  awake. `Clamshell Sleep ... Using Batt` killed it for 11.5h on 10-08 and 54h
  across the 10-09 weekend, and open positions sailed past their 30m horizon
  exit to the broker stop - a bounded trade silently became a weekend one.
  Session coverage ran 5/7 hours on 10-05 and 10-08. `caffeinate -i` was
  already set and does not cover clamshell; `-is` only asserts on AC. No
  software flag fixes a closed lid on battery. systemd units are in `deploy/`;
  the box itself is the next step.

**Standing conclusion, unchanged since 2026-09-15:** nothing tested beats
holding the index, and more trades on an inverted signal lose faster. What has
improved is mechanical - trades place, exits are symmetric in cost, and the
report tells the truth. Account R8,203.22 against a R8,025.16 brake.

---

## 2026-09-07 - Day Target grows bands; new Exness demo (R10k, ZAR)

- **Broker:** Exness deactivated demo `414117435` after ~21 days idle and restoring it did not bring the login back - MetaApi kept failing with `ValidationError: not able to connect to your broker`. Replaced by a fresh demo **`416323833@Exness-MT5Trial14`**, MetaApi account `ee003d70-5789-477f-ad1f-8c6979ba9a81`; the old MetaApi account is undeployed so it stops burning credit. First trades since 2026-08-21 opened the same afternoon.
- **Currency changed:** the new demo is **10,000 ZAR**, not $100k USD paper. Every risk number in `risk_settings` was tuned against the old balance and is now denominated in rand - `_day_guard` reads `account_information()["equity"]`, so the day bands are in whatever the account is.
- **Day policy, all four numbers variable** (user's call, 2026-09-07), every band relative to `daily_target`:
  - `daily_target` **R1 000** - SOFT stop: stop opening trades, let open winners run.
  - `daily_target_stretch` **R500** - target + stretch (**R1 500**) hard-closes and banks.
  - `target_giveback_pct` **20%** - once the target was reached, decaying to **+R800** closes and banks. A reached goal must not evaporate.
  - `target_loss_pct` **50%** - the day closes out and stands down at **-R500**.
- **`day_soft_on`** records "target reached today" - it arms the give-back band and keeps new entries off across a runner restart, and clears at the UTC roll like `day_banked_on`. Banking clears it.
- **The loss floor outranks learn-mode leniency.** `learn` is lenient about losses because they are tuition, but an explicit day floor is an instruction, not tuition.
- **Known conflict:** `max_daily_loss` is still **150**, a leftover USD figure. In `learn` mode its catastrophic floor (3x = -R450) trips *before* the new -R500 day floor, costing a 2h cooldown first. Needs resizing for a R10k rand account.
- **Log rotation hazard (learned the hard way):** `logs/` sits under `~/Desktop`, which is TCC-protected. The runner's log file carries a `com.apple.macl` grant; **creating a new file loses it** and launchd then dies at `EX_CONFIG` before exec, writing nothing at all - which reads exactly like a hang. Truncate in place (`: > file`), never recreate.

## 2026-09-16 - The gate, as code. Four candidates in, four out.

Chose option 2 (leave trading off, build against the gate). First step: `control/reports/deep-review-20260915114602.md` section 7 turned into executable conditions - `python -m argus gate` - so no candidate can skip one the way the 6,831-config sweep skipped all of them. Conditions 1-6 run offline; 7 (60-day shadow) and 8 (min lot live) come after.

Four **pre-registered** candidates, each with a stated reason and horizon before any test ran, all declared LONG-ONLY up front, all on daily bars (the old system tested everything at 12 hours; the literature-backed effects live at daily-to-monthly scale):

| candidate | real | random-timing null | p | buy & hold | folds |
|---|---|---|---|---|---|
| tsmom_3m_hold_21d | +95.9% | +138.1% | 0.804 | **+271.1%** | +7/8 |
| tsmom_12m_hold_21d | +153.4% | +144.4% | 0.455 | **+271.1%** | +7/8 |
| vol_regime_long_hold_21d | +93.6% | +97.8% | 0.541 | **+271.1%** | +6/8 |
| trend_200d_hold_21d | +151.3% | +140.6% | 0.405 | **+271.1%** | +7/8 |

**All four fail.** Every one is statistically indistinguishable from entering at random on the same series (p = 0.41-0.80), and every one is beaten badly by simply holding. The rolling folds look healthy (+6 to +7 of 8) precisely because they are measuring drift, not skill - which is why folds alone are not a test.

**Two bugs in my own gate, caught before the results were believed:**
1. `cond_folds` sliced the data per fold, so a rule needing a 252-bar lookback had no history inside a ~118-bar fold and every fold returned zero trades. Fixed: signals are computed on the full series and trades are attributed to folds by entry index.
2. **The demeaned block bootstrap is not a valid null for a long-only rule.** Demeaning strips the drift out of the null while the strategy still collects it, so ANY long-biased rule clears it trivially - the first run reported four spurious passes at p = 0.02-0.05. Replaced with a RANDOM-TIMING null: identical trade count and holding period, entries placed at random on the real, drifting series. That isolates the only thing a timing rule can add. Under the correct null all four passes vanished.

**The honest caveat:** the sample is ~950 daily bars (2.6 years) of a rising market. Trend and vol-timing rules are *designed* to underperform buy-and-hold in a bull run and to earn their keep in a drawdown, and there is barely one in this window. This is not evidence the literature is wrong; it is evidence **this dataset cannot evaluate these rules**, and that within it, timing cost money. Testing them properly needs 10-20 years spanning 2000-02 and 2008 - available from a data vendor, not from a CFD broker's candle history.

**Config ledger: 8 of 20 examined** (the four buggy runs count - examinations are examinations, and pretending otherwise is how p-hacking starts).

## 2026-09-15 - STOP. The signal loses to a coin toss, and trading is off.

Three independent tests, all pointing the same way. Reports in `control/reports/`.

- **Permutation null** (`python -m argus validate`). Shuffle the real hourly returns - same distribution, same fat tails, order destroyed, and with it every trend and momentum run - then replay the live config 120 times. Real **+13.22%** (1,467 trades, WR 59.3%); null mean **+24.85%**, p95 +66.47%. **81 of 120 shuffles beat the real result, p = 0.678.** The real result sits at the 32nd percentile of noise: the system does *worse* on the market's real ordering than on no ordering at all. Score null: pure noise clears the 0.65 conviction bar **44.1%** of the time. Eight rolling folds: +9.8, -0.7, -11.7, -2.3, +5.2, +1.9, +5.5, -4.6.
- **Hypothesis bench** (`python -m argus hypotheses`). Six genuinely different families - the live composite as control, RSI mean-reversion, breakout continuation, time-of-day, vol-regime momentum, overnight gap fade - each against its own permutation null, Bonferroni-corrected up front. **Survivors: NONE.** Every family underperforms its own noise null; win rates 45.6-49.3%.
- **Component quintiles** (`python -m argus components`). 39,270 bar-observations, no trade simulation, no thresholds - just "given this reading, what happened next". `sig_trend` FLAT (spread inside round-trip cost). `sig_rsi`, `sig_momentum`, `sig_structure`, and the composite `score` all NON-MONOTONE. **And the composite is weakly anti-predictive**: the most bearish quintile (score -1.0 to -0.57) precedes the *best* mean forward return (+0.0747%), the most bullish precedes +0.0207%. Every quintile is positive, because the only real effect in the data is upward drift of roughly +0.05% per 12 hours - and the book was 96% short. **The system was systematically betting against the one thing in the data that was real.**

**Why the sweep's "+18.2% out-of-sample edge" was never real:** it is the maximum of 6,831 draws against a single 30% holdout, on an engine whose zero-information baseline is **+25%** (long-leaning signal, indices rose across the sample). It was sub-noise the day it was reported. Checked and cleared one alternative explanation: `replay.py:128` resolves a same-bar stop/target touch as the STOP, the pessimistic choice, so the baseline is real beta, not an engine bug. The 0.37R median MFE and the +18.2% were never compatible; the MFE was telling the truth.

**Applied:** `kill_switch = true`, `pilot_enabled = false`. `equity_peak` restored to the true **10,710.07** - against that the account is **-16.7%**, which means the 10% drawdown brake had already fired and was only silent because of the reset made on 2026-09-09. `lot_multiplier` 8 -> 1, `critic_max_risk_pct` 2.0 -> 1.0, `max_daily_loss` -> 120, `max_trades_per_day` -> 1. The critic's `one_way_book` and `expectancy_drift` promoted from warn to **BLOCK**: each fired ~155 times a day for a week, each was right, and neither stopped anything, because a warning is a thing you scroll past.

**Not built, deliberately:** Fable's shadow-logger recommendation was to answer "does sign(score) predict sign of forward return" over ~100 signals in 60 days. The component quintile table answers that question now, from 39,270 observations, and the answer is no. Building a three-month experiment to re-derive a settled result would be theatre.

**The prize, honestly sized:** a sound system at 1-2 trades a month and 1% risk on a R9,000 account returns perhaps R900-1,800 a year. This account is tuition and infrastructure, not income.

**What survives and is worth keeping:** the validation harness (`validate`, `hypotheses`, `components`) turns "is this real?" from a month of live losses into minutes of compute; the critic; the MFE/MAE reconstructor; and the rule that no signal trades until it clears the gate in `control/reports/deep-review-20260915114602.md` section 7.

## 2026-09-14 - The 60-trade test: one instrument, one position, 1% risk

Applied in full from the Fable 5.1 deep review (`control/reports/deep-review-20260914145432.md`). Its central finding: **not one of 138 trades had run the configuration the walk-forward sweep supports.** `horizon_minutes` was 720 from 2026-09-11, but the manager closed 39 of 41 trades long before it - so the live exit was never the backtested exit and the test had not begun.

- **Make the live exit the backtested exit.** `manager_exits = false` - time-decay, velocity-take, giveback and profit-lock all off. Broker-side SL/TP and the 720m horizon are now the only exits, which is what the sweep scored. US500m `sl 52 / tp 78`: 52 is 1.5x the measured 35.3pt 720m range, so it binds on ~5-10% of trades instead of the ~35-40% a 26pt stop would.
- **Collapse the book to one bet.** `instruments = [US500m]`, `max_open_positions = 1`, `cooldown_minutes = 720`. The three US indices opened on the same score within 10-20 seconds and moved together - R381 per signal event, 4.3% of equity. US30m and USTECm cannot be funded at 1% risk on this account at their 0.05 lot floor (R154-169 per trade); US500m can, at 0.11 lots for R92 = **1.02%**.
- **Freeze the hypothesis.** `pilot_min_score 0.65`; `scout_enabled = false`, `probation_enabled = false` (15 of 41 Era B trades were scout/probation, 3W/12L, -R150 - half the era's loss on trades the system said not to take); `self_tune` and `learn_weights` off, because they were training on a 100%-short, one-regime, 40-trade book.
- **`daily_target` 1000 -> 0.** Even if the 720m edge is real it is ~R4/trade; a R1,000 target is 11% of equity, and the gap between those two numbers is what produced 65 trades a day at 0.5 lots. `max_daily_loss` 500 -> 90. The **10% account drawdown brake is now the operative guard** - the day guard is near-inert at one position and 1% risk, which is correct.
- **`max_trades_per_day` 8 -> 3.** At a 720m hold and a 720m cooldown, more would mean overlapping views.

**Scorecard rules, fixed in advance.** 60 trades (~2-3 months at 0.5-1.5 signals/day). WR >= 58% and mean R > +0.05 -> the sweep is probably real, extend to 200. WR 50-56% -> an edge of a few rand per trade; stop as a trading system, keep as research. WR < 50% or mean R < 0 -> selection artifact, stop. Abort early if a random-walk null puts >10% of |score| above 0.65, or if a non-overlapping rolling walk-forward loses the 720m result. Fossil-era trades, scouts, and everything at 60 minutes stay off the scorecard.

**Still open from the review:** the four evidence inputs are collinear (every reason string in 138 trades has all four agreeing; the sweep is weight-insensitive) - the composite is one momentum score, not four. And "sitting on 2h support" is a long setup being used to short, while the two genuine breakdown trades went 2/2. Neither is addressed by this test.

## 2026-09-11 - Adopt the swept config: the horizon was a fifth of the signal's timescale

- **The week:** 10,000 -> 8,997.90 ZAR, **-R1,002 (-10.0%)**. +401, -510, -497, +180, -500. The day floor caught three of the five days at almost exactly -R500, so the guards worked; the strategy did not.
- **2026-09-11 was 2 wins from 20 trades**, all short, into indices that rose all day (US30m 52,178 -> 52,367). Not variance - a structural mismatch.
- **Root cause: timescale.** The analyzer reads **1h bars x 120 = 5 days** of trend, so its opinion describes a multi-day move. The holding horizon was **60 minutes**. The bot was shorting a five-day downtrend and being stopped out by hour-long counter-rallies. The sweep had already said this: the only `out-of-sample edge` configs are 1h bars at a **720m horizon** (+18.2%, 60.6% over 2,469 trades, walk-forward 70/30). We were running a 12-hour signal on a 1-hour leash.
- **The analyzer is NOT sign-broken** - fed a clean uptrend it returns +1.000. The 560:26 short skew is the 5-day window having been genuinely bearish, plus a mild short lean on flat data (a dead-flat series scores -0.130, worth a look).
- **Adopted:** `horizon_minutes` 60 -> **720**; weights to the sweep winner (trend .25 / rsi .25 / **momentum .40** / structure .10 - momentum carries far more than the .25 it had); `pilot_min_score` 0.65 -> **0.50**; `max_trades_per_day` 24 -> **8** (a 12-hour hold cannot support 20 entries a day, and frequency is what turned two bad days into a bad week).
- **Geometry re-derived from the paginated noise scale** at the new horizon: US30m sl 211 / tp 316, USTECm 193 / 290, US500m 26 / 39 - stop at 0.8x the median 720m range, target 1.5x the stop. At minimum volume that risks R169 / R154 / R6, all inside the 2% ceiling. Critic passes all three.
- **Expect FEWER trades.** Two or three entries a day, not twenty. The +18.2% came from patience.

## 2026-09-09 - THE BRAIN WAS FROZEN FOR A MONTH (root cause of the whole record)

- **Every trade since 2026-08-13 was fired off a fossil.** `brain_state.US30m` sat at `score -0.71`, written **2026-08-13 03:18 UTC**, for 27 days. US500m froze 2026-08-20, USTECm 2026-08-13.
- **Mechanism:** `analysis.maybe_emit()` returns `None` when `len(closes) < MIN_BARS` (60) - and it returns **before** the `brain_state` write, so a starved analyzer stops publishing *silently*. The analyzer reads `brain_settings.analysis_timeframe = '1h'`, but `runner._collect_candles()` only ever stores `'1m'`. The 5m/15m/1h series were backfilled once and died on 2026-08-13; `_closes('US30m')` now returns 30 bars against a floor of 60.
- **What that explains, all of it:** 94 of 94 trades short (a frozen bearish score); all 45 US30m trades sharing one byte-identical `reason` string; the 15-minute re-entry cadence (the standing-conviction pass runs every 900s off the stale brain, and `cooldown_minutes = 60` never applied to it); and why the direction "looked right" - a fossil bearish score happened to sit in a falling market.
- **Every performance conclusion drawn from 2026-08-13 onward is void**, including "the bot got the direction right and lost anyway" (2026-09-09) and the exit-floor change of 2026-09-08 that was tuned against this record.
- **Found by the critic's layer 2**, not by a human and not by layer 1: it flagged `frozen_signal_inputs` from the identical reason strings, which led to the timestamp. Layer 1 now carries a `stale_brain` check (block, >90 min) - an opinion with a timestamp is checkable, and nobody was checking it.
- **Still to fix:** either aggregate 1h bars from the live 1m series in `_closes`, or have `_collect_candles` maintain the higher timeframes. `maybe_emit` should also publish *something* (or log loudly) when it starves, instead of returning None past the write.

## 2026-09-02 - The Day Target: a won day stays won

- **Decision:** `risk_settings.daily_target` (dollars, editable from the portal's risk panel, `0` = off). When the day's P&L reaches it, the Day Guard closes argus's own open positions, banks the day, and opens no new trade until 00:00 UTC. The beacon reads `scheduled` while banked.
- **Applies in both guard modes.** The loss side is lenient in `learn` (a catastrophic floor with a 2h cooldown, because losses are tuition) - the profit side is not. Giving a reached target back teaches nothing worth learning.
- **The lock lives in the DB** (`risk_settings.day_banked_on`), not in the runner's memory: launchd respawns the runner constantly, and an in-memory lock would be forgotten on the next crash - exactly how `_day_locked` behaves for the `prove`-mode loss guard today. It clears itself when the UTC date rolls.
- **Raising the target mid-session does not reopen the day** on its own - the lock has to be cleared. The risk panel shows "Target hit - banked for today" with a **Resume trading today** link that does it.
- **Alternatives considered:** recomputing the lock from equity each cycle (stateless, but re-trips and re-logs on every restart); a 2h cooldown like the learn-mode loss floor (defeats the point - the target is a stopping point, not a pause).

## 2026-08-06 - PAPER PILOT: deliberate Stage-3-gate override — the bot may trade its signals

- **Decision (user's explicit call):** the bot now opens DEMO trades from its own technical signals, ahead of any backtest. Only strong opinions trade (|score| ≥ 0.5), minimum volume, broker-side SL/TP from the risk profile, one pilot position per instrument, instrument allow-list and max-positions guardrails intact, kill switch stops it. Every pilot trade carries its signal reasoning (`PILOT: ...`) and links to the signal row.
- **What this is:** an eyes-open forward test on paper - the trade log becomes live evidence of whether the signals have an edge, complementing (not replacing) Stage 3 backtesting. `src/argus/pilot.py`; enabled via `risk_settings.pilot_enabled` (max positions raised 3→6 for room alongside manual tests).
- **What this is NOT:** permission creep toward real money. The demo-only guard is untouched; the Stage 7 gate stands.
- **Also:** test trades now carry `is_test` and are excluded from every performance statistic - a plumbing round-trip is not a trading record.

## 2026-08-06 - Users, environments, branches, and a public link

- **Users:** the portal is behind Supabase Auth (email/password). All portal reads/writes require a signed-in user (RLS `to authenticated`); the bot's service role is unaffected. Accounts are issued with `scripts/create_user.py` (operator-only - needs the service key). First user: aidan@customapp.co.za. Per-user broker accounts (user 1 vs user 2 trading different accounts) is future work - the auth foundation for it now exists.
- **Environments:** `ARGUS_ENV` = dev | demo | prod. dev/demo ALWAYS run the demo account (`config/settings.toml`); prod reads `config/settings.prod.toml`, which must not exist until the Stage 7 go-live gate passes - the bot refuses to start in prod without it, and the portal's prod entry is deliberately empty. Structurally, prod cannot look at money until we provision it on purpose.
- **Branches:** `dev` (work) → `demo` (manager-demo line, deployed) → `prod` (money era). Pushed to GitHub (Customapp-PTY-LTD/argus).
- **Hosting:** AWS Amplify app `Argus` (dw5eoj619arom, eu-west-1), manual zip deploys of `admin-portal/` for now (git-connected CI later if wanted). Live at https://demo.dw5eoj619arom.amplifyapp.com and **https://argus.customapp.co.za** (Route53 zone in-account; certificate auto-validating).

## 2026-08-06 - Backtests page replaced by Bot Brain (human-correctable thinking)

- **Decision:** the portal's Backtests page is retired (Stage 3 backtests will surface their results elsewhere when they exist) in favor of **Bot Brain**: the bot publishes its current reasoning per instrument (`brain_state`, every analysis pass, opinionated or not), and the human corrects the thinking two ways - (a) tuning `brain_settings` (opinion threshold, prediction horizon, cooldown, evidence weights), read by the bot on its next pass; (b) per-opinion agree/disagree verdicts on signals (`human_verdict`), which become labeled data for Stage 6 offline retraining.
- **Why:** the user wants to see what the bot thinks and correct it - a live feedback loop beats a placeholder page. Trades page also now shows a **loss rate** when the closed record is under 50% wins - no hiding behind a sub-50 "win rate".

## 2026-08-06 - Chart-trend analysis: the bot forms graded predictions (no trading)

- **Decision:** ahead of Stage 2 news, the runner analyzes the candle knowledge base (~1/min per instrument): EMA20/50 cross, RSI(14), 30-minute momentum → a composite score in [-1, 1] with the evidence spelled out. Opinions (|score| ≥ 0.20) are recorded as `signals` rows (kind `technical`) with a **30-minute prediction horizon**; after the horizon the bot grades itself against the actual forward return and writes the outcome back. The portal's Signals page shows each prediction, its grade, and the running **prediction accuracy** - the learning scoreboard.
- **What this is and is not:** rule-based analysis and honest self-grading - the substrate learning needs. It does NOT trade (Stage 3 gate stands: no automated trading until the graded record shows a defensible edge), and parameter tuning from this record is Stage 6's offline retraining, not live adjustment.
- **First signal (same day):** `USTECm 1m trend bullish (+0.24): EMA20>EMA50 (+0.015%), RSI 51, 30m +0.05%` - graded 30 minutes later by reality.

## 2026-08-06 - Exness demo is the trading account; first index trade executed

- **Decision:** The demo account is now **Exness `414117435 @ Exness-MT5Trial6`** (USD 10,000, 1:200), replacing the MetaQuotes instant demo (undeployed from MetaApi to stop credit burn). Exness Standard suffixes symbols with `m`: the test instruments are **`US500m`, `USTECm`, `US30m`** - all verified TRADE_MODE_FULL programmatically. Exness is also the leading go-live candidate (FSCA, SA-accepting, ZAR accounts), so demo→live stays on one broker.
- **Proven same day:** first index trade through the full stack - long 0.05 `US30m` @ 54530.6, closed @ 54527.5, realized -$0.16 (spread cost). The record stands next to the EURUSD +$0.02 - both logged with reasons in `trades`/`decisions`.
- **Lesson recorded:** MT5 symbol names are case-sensitive and broker-specific - discover them programmatically per account, never assume.

## 2026-08-06 - Test instruments: US indices (US500, USTEC, US30)

- **Decision:** argus tests on the S&P 500 (`US500`), Nasdaq 100 (`USTEC`) and Dow (`US30`). Set in `risk_settings.instruments`; shapes Stage 2 news sourcing toward US markets/macro coverage.
- **Found in practice:** the MetaQuotes instant demo QUOTES all three but has them **trade-disabled** (`SYMBOL_TRADE_MODE_DISABLED` - verified programmatically). Only forex trades on it. A broker MT5 demo (HFM/Exness - both enable index CFDs) replaces the instant demo next; MetaApi makes that a credential swap.
- **Pipeline proven anyway (same day):** manual trade CLI (`python -m argus trade buy|sell|close|positions`) executed a full lifecycle on EURUSD - opened 0.01 @ 1.15488, closed @ 1.1549, realized +$0.02, all logged to decisions/trades/snapshots with reasons. argus's first trade was profitable by two cents.

## 2026-08-06 - Demo-phase broker: MT5 via MetaApi, with paid top-up (OANDA tried and dropped)

- **Decision (final for the demo phase, after two reversals the same day):** argus connects to the MT5 demo account **5054026237 @ MetaQuotes-Demo** through **MetaApi**, accepting a small billing top-up (~$10-15/month per deployed account) since their free tier does not cover deployment. `scripts/stage1_metaapi_probe.py` is the Stage 1 gate.
- **The OANDA detour, honestly:** OANDA v20 was adopted earlier today (free, good API), and a full client was built (`src/argus/broker/oanda_client.py`, kept in the repo). Dropped because (a) OANDA's demo signup routed to their MT5 product, which the v20 API cannot see - getting to an fxTrade practice account + API token was a maze - and (b) OANDA does not onboard South African residents for live accounts, so it could never be the go-live broker anyway.
- **Still true regardless of broker:** the broker layer (`src/argus/broker/`) is the swap seam - the engine codes against the client interface, so the mandatory go-live broker change (SA-accepting, FSCA-regulated, ZAR) is one new client module, not a rewrite.
- **Why MetaApi survives go-live (unlike OANDA):** every SA go-live candidate (HFM, Exness, Khwezi, IG) is an MT5 broker, and MetaApi bridges any MT5 broker. So the Stage 7 broker change becomes a credential swap on the same integration - not new code. Caveat that stands: MetaApi holding *live* account credentials is a real custody risk, so the Stage 7 security review still decides whether the bridge or self-hosted MT5 carries real money.
- **Schema impact (kept):** `bot_status.mt5_connected` renamed to `broker_connected` (migration `20260806130000_broker_agnostic.sql`) - broker-agnostic either way.

## 2026-08-06 - API-first connectivity: no self-hosted trading terminal, MT5 not required

- **Decision:** argus talks to its broker through a cloud API only - nobody runs a MetaTrader terminal, Windows box, VM or VPS on our side, ever. The platform can be (a) a broker with a native trading API (OANDA, IG, Capital.com, cTrader Open API), or (b) an MT5 broker bridged through MetaApi's cloud. **Platform choice is the open Stage 1 question** - MT5 itself is no longer a requirement, just one option. The bot stays in Python and runs anywhere (Mac during development; a managed worker at Stage 4/5).
- **Why:** The official `MetaTrader5` package is Windows-only and needs a terminal running 24/7 - unacceptable operational burden. A native broker API is the simplest possible pipe (bot → HTTPS → broker); MetaApi is the fallback if the chosen broker is MT5-only.
- **Superseded within docs/plan.md:** the plan's "MT5 integration: MetaTrader5 pip package" line. The staged build order and ground rules stand unchanged.
- **Alternatives considered:** Windows VPS (machine to babysit); Parallels VM (Mac must stay awake - not viable); MQL5 bridge EA in the Mac MT5 app (kept at `mt5/ArgusStage1Probe.mq5` for manual verification if an MT5 account materialises).

## 2026-08-06 - Supabase adopted as the shared database (supersedes SQLite)

- **Decision:** The trade/decision log lives in the Supabase project **Argus** (`wyiapfxzzyzzacbqxiwq`, West EU Ireland), not local SQLite. Schema v1 (`supabase/migrations/`): `bot_status`, `risk_settings`, `signals`, `decisions`, `trades`, `backtests`, `account_snapshots`, with RLS. The bot writes via the service role key (stdlib PostgREST client, `src/argus/storage/`); the portal reads with the anon key. Risk settings are DB rows edited from the portal; the bot polls `kill_switch` every heartbeat. **Settles the bot ↔ portal contract question** (shared hosted DB, not a bot-served HTTP API).
- **Why:** The portal is a browser SPA and cannot read a local SQLite file. A hosted Postgres gives bot and portal one source of truth, and the company already runs on Supabase (FruitLive), so conventions and tooling carry over.
- **Dev-only posture, to revisit when auth lands:** anon may `UPDATE risk_settings` (the portal has no sign-in yet). Lock this down with the auth stage.
- **Alternatives considered:** bot-served HTTP API (more moving parts, needs hosting before Stage 1 even starts); SQLite plus a sync job (two sources of truth).

## 2026-08-06 - Bot heartbeat service is the first running code

- **Decision:** `python -m argus` runs a heartbeat loop: writes `bot_status` (state + `last_heartbeat`) every 15s, honors the portal's kill switch within one beat, stands down to `standby` on SIGINT/SIGTERM. A crashed bot leaves a stale heartbeat, which the portal reports as `stale — no heartbeat` rather than trusting the last written state.
- **Why:** Proves the bot ↔ DB ↔ portal chain end to end before any trading stage opens, and gives every later stage (MT5 poller, news poller, engine) a running process to bolt onto. No trading logic — Stage 1 remains gated on the broker decision.

## 2026-08-06 - ZAR is the system currency

- **Decision:** Accounts are ZAR-denominated. Instruments stay quoted in their own terms (EURUSD, XAUUSD, ...); P&L, equity, balance and risk limits are expressed in rand. The portal formats money per the company convention (`R` + `en-ZA` locale, as in FruitLive). USD-denominated accounts may come later - the `currency` field is threaded through the data layer so supporting them is a data change, not a UI change.
- **Why:** We are a South African operation; the MT5 demo account will be opened with a ZAR broker. No multi-currency complexity before there is a real second currency.

## 2026-08-06 - Two-surface architecture: bot (API side) + admin portal

- **Decision:** The project has two surfaces. The **bot side** (`src/argus/`, Python) is the API side - it makes and executes decisions and logs every trade, decision, and signal. The **admin portal** (`admin-portal/`) is the watch/tuning side - it reads that log so users can judge how strong a trader the bot is (trades, win rate, backtests) and tweak it where necessary (risk parameters, thresholds, instruments, kill switch).
- **Why:** Clean separation: the bot never renders UI, the portal never trades. The portal's `data-functions.js` is already the single seam - it swaps from mock data to the bot's real data without touching modules. The portal's Trades/Backtests views are the "how strong is it" evaluation surface; Risk & Settings is the "tweak it" surface.
- **Alternatives considered:** Bot-embedded dashboard (couples trading uptime to UI changes); WhatsApp-only monitoring (fine for alerts, too thin for evaluation and tuning).

## 2026-08-05 - Admin portal scaffolded on the company SPA standard

- **Decision:** Build the monitoring UI as `admin-portal/` using the company pattern from FruitLive: `appRouter-core.js` + `appRouter.js` + `appRouteConfig.json` for routing, `data-functions.js` as the only data access layer, `modules/<name>/{html,css,js}` folders, and the Phoenix theme convention (`--phoenix-*` variables, local vendor placeholders). Aesthetic is argus's own: dark watch-desk terminal, amber eye accent, mono numerals.
- **Why:** Team familiarity - anyone who has worked on FruitLive can work on this portal. No DB exists yet, so every `dataFunctions` getter serves clearly-flagged mock data behind the same async API the real backend will use; wiring the backend later means editing one file, not five modules.
- **Alternatives considered:** Next.js/React app (heavier than needed, off-standard); waiting for the DB before building any UI (loses the demo/dev value of having the watch desk shaped now).

## 2026-08-05 - Project named "argus", private repo

- **Decision:** Codename `argus`; private GitHub repo under `aidankeown`.
- **Why:** The hundred-eyed watchman fits a bot that never stops scanning headlines. Private because the repo will reference broker/API configuration.
- **Alternatives considered:** alphapilot, kestrel, blackbird, tradepilot, mt5-news-trader.

## 2026-08-05 - Demo-only, gated build order adopted

- **Decision:** Follow the staged plan in [../docs/plan.md](../docs/plan.md): backtesting before any trading logic, paper trading before any go-live discussion, offline batch retraining only.
- **Why:** Skipping stages is the most common way news-trading projects lose money or build false confidence in a broken signal.

## 2026-08-06 - Stage 2 opened: RSS + lexicon sentiment, zero trading

- **Decision:** News ingestion v1 uses free keyless RSS feeds (CNBC Markets, Yahoo Finance, MarketWatch/Dow Jones) polled every ~3 minutes by the runner, scored by a built-in financial sentiment lexicon (`src/argus/news/`), logged to `signals` (kind='news', 60-min horizon) and graded against the market by the same grader as the chart signals. News signals trigger ZERO trades.
- **Why (cost/latency/coverage):** RSS is $0 and keyless vs NewsAPI (24h delay on free tier - useless for trading), Alpha Vantage (25 calls/day), Finnhub (key + rate limits). Latency is minutes - fine for v1 whose only job is building a graded accuracy record. Coverage: three major US-market desks; the lexicon is deliberately crude and the grading will tell us exactly how crude. Upgrade path: LLM scoring per plan.md once the record justifies spend.
- **Alternatives considered:** Finnhub free tier (real-time but keyed, saved as v2 candidate); NewsAPI (delayed); GDELT (heavy, macro-noisy); LLM scoring now (cost before evidence).

## 2026-08-06 - Self-calibration: argus adjusts its own trade threshold (bounded)

- **Decision:** Every ~30 min (toggleable from the Bot Brain page, `brain_settings.self_tune`), argus reviews its last 20 reality-graded opinions: accuracy ≥60% lowers `pilot_min_score` one step of 0.05 (confidence earned), ≤40% raises it (trust re-earned). Hard bounds 0.25–0.70; every adjustment is a logged decision row; human settings always take effect immediately and argus nudges from wherever the human set it.
- **Why:** The user asked for the controlling AI to set its own confidence. This is the honest version: confidence calibration driven by the graded record, bounded and auditable. Full weight retraining stays offline per the ground rules (Stage 6).
- **Alternatives considered:** Live weight self-modification (violates the offline-retraining ground rule); unbounded threshold moves (a lucky streak could floor the bar).

## 2026-08-06 - Learn mode: argus decides its own strongest configuration

- **Decision:** Chart-analysis learning added and switched on (user: "it must decide what the strongest configuration is"). Hourly batch pass (`learn_weights`, brain_settings toggle) over up to 200 graded technical signals: each stored indicator snapshot is scored against the actual forward return, per-indicator hit rates become the evidence weights — capped moves of 0.10/pass, floor 0.10 per indicator, every re-weighting logged as a decision. Runs alongside the ~30-min confidence self-calibration; together they are learn mode.
- **Why:** Grading told argus *that* it was wrong; learning makes it change *how it thinks* because of it. Batch-over-logged-record honors the offline-retraining ground rule — no per-trade adaptation. Human edits on the Bot Brain page always apply immediately; the learner nudges from wherever the human set them.
- **Alternatives considered:** Per-trade weight updates (live RL — violates ground rules); learning the horizon/cooldown too (deferred — one learned dimension at a time keeps cause and effect readable in the decisions feed).

## 2026-08-06 - Chart-analysis trading knowledge: structure evidence + the playbook

- **Decision:** Two additions so argus learns *how to trade* from chart trends and its own thinking patterns (user's framing). (1) **Structure** joins the evidence blend as a fourth weighted reading: price vs the prior 2h range - breakouts above resistance / breakdowns below support are the strongest structural evidence, range position leans the reading between them. Vocabulary from the classic literature the user supplied: Fidelity "Identifying Chart Patterns" (support/resistance/breakouts) and OANDA's introduction to technical analysis (trend/momentum/RSI, already implemented). Deeper pattern recognition (double tops, head-and-shoulders) is a v2 candidate. (2) **The playbook** (`playbook` table): every bot trade is fingerprinted by its setup (side | trend direction | structure), closed trades bank P&L against the setup, and setups with >=5 trades, win rate <35% and net-negative P&L are refused - each refusal a logged decision. Visible on the Bot Brain page.
- **Why:** Grading + weight learning teach argus to predict; the playbook teaches it to trade - it stops repeating entries that its own record proves are losers. Coarse fingerprint (20 cells) on purpose so setups accumulate verdicts fast.
- **Alternatives considered:** Fine-grained fingerprints incl. RSI zone and momentum (240 cells - too sparse to learn from in days); ML classifier over entries (Stage 6 material, needs the very record the playbook is building).

## 2026-08-06 - US economic calendar: argus knows what moves the market when

- **Decision:** ForexFactory's free weekly calendar feed (no key) pulled ~every 4h into `econ_events` (USD events, impact-rated). The pilot STANDS ASIDE from 10 min before to 5 min after every high-impact release (logged decisions); the dashboard shows the upcoming movers. First live catch: tomorrow's Non-Farm Payrolls trio (2026-08-07 12:30 UTC).
- **Why (cost/latency/coverage):** $0 and keyless vs Trading Economics (keyed, paid tiers); weekly-refresh latency is fine for scheduled events known days ahead; covers exactly the releases that whipsaw US indices (CPI, FOMC, NFP, PMI...). A trend model trading into scheduled whipsaw is gambling, not analysis.
- **Alternatives considered:** Trading Economics API (cost before evidence); scraping Investing.com (brittle, ToS-hostile); trading the news reaction itself (a different, later strategy - needs the news record Stage 2 is building).

## 2026-08-06 - Stage 3 opened: replay harness, and the 5-minute horizon falsified

- **Decision:** Built `argus backtest` (src/argus/backtest/replay.py): backfills 1m candles from MetaApi, replays the SAME analyzer code the live bot runs, grades every simulated opinion against the actual forward return, re-weights evidence from the full sample, picks the trade threshold from accuracy-by-conviction buckets, and seeds the playbook's separate bt_* columns (percent returns - sims never mix with the broker-verified live record; the pilot only consults the backtest record when the live record is thin, and demands 2x the trades). Runs recorded in `backtests`.
- **First honest verdicts (this week, 3 indices, ~4,900 bars each):** at the live 5m horizon - 580 opinions, 49% accuracy, 404 sim trades, 36% wins, -5.0% net: NO EDGE. Horizon sweep on identical data: 5m 50%/-4.57%, 15m 52%/-1.31%, 30m 53%/-0.38%, 60m 57%/+3.71% with 60% accuracy at conviction >=0.65. The trend model's edge exists and lives at longer horizons; 5m churned against the spread.
- **Adopted (argus deciding its strongest configuration, per user):** horizon 60m, cooldown 30m, threshold 0.60; weights equalized at 0.25 pending stronger per-indicator evidence. All applied to live settings and logged as decisions.
- **Why this order was wrong and is now right:** the plan always said backtest before trading; the paper pilot ran first as a logged gate override. The harness now exists - future config changes get replayed before they get traded.

## 2026-08-07 - Positions ride through the close (day-1 bell close-out retired)

- **Decision:** The day-1 "close everything at the US bell" instruction is retired. Positions now ride on the bot's own exit discipline (broker-side SL/TP, horizon reviews, conviction extensions, kill switch). User's correction arrived moments after the day-1 close-out executed (US500m +0.07, USTECm -4.18) - logged honestly.
- **Why:** The sweep-adopted configuration is a position trader (15m bars, 6h horizons, up to 18h at the extension cap). Its out-of-sample edge (+11.96%, 54.7% wins over 8 years) comes precisely from holding through sessions; a forced bell-close amputates the winners it was selected for.

## 2026-08-07 - Book knowledge enters as hypotheses, never on authority

- **Decision:** docs/knowledge.md is the knowledge base: the public trading canon (Murphy, Elder, Wilder, Wyckoff, Van Tharp, Douglas) distilled into rules - ten already implemented and earning grades, seven queued as sweep candidates (Triple-Screen higher-timeframe veto, ATR-scaled exits, double tops, volume confirmation, RSI divergence, time-of-day gates, equity-fraction sizing). Every candidate must survive walk-forward validation before it touches the live bot.
- **Why:** "Include books" the honest way - a bot can't read prose, and even classic teachings are hypotheses until the archive grades them. This also gives future sweeps a principled backlog instead of random knob-turning.

## 2026-08-11 - Profit protection: grab what's offered, cut what's dead

- **Decision:** Three exit rules added ahead of the time-decay clock, after a trade peaked +$39 and rode back to a loss on a 12h horizon. (1) **Breakeven lock** - once a trade peaks past 40% of its target, the broker-side stop moves to entry: a winner structurally cannot become a loser, even if the bot dies. (2) **Profit protect** - if a trade gives back half its peak after that threshold, argus banks the rest immediately. (3) **Flip cut** - a losing trade whose brain conviction has flipped hard against it is closed at the smaller loss instead of waiting out 75% of the horizon. Peak tracking persists on the trades row (survives restarts).
- **Why (user's framing, adopted):** "if a trade is profitable then grab it and move on; if it is not profitable then assess and accept the lower loss." This is the canon's 'never let a winner become a loser' - it was in the books list, unimplemented; the $39 round-trip was the gap made visible.
- **Honest caveat:** the sweep simulator does not yet model these three rules, so future sweep verdicts slightly understate/overstate configs vs live behavior until the sim is aligned (queued).

## 2026-08-12 - Stage 6 staged: the weekly retraining ritual

- **Decision:** Retraining is now a scheduled discipline, not an ad-hoc habit. Saturdays 10:00 (launchd `za.co.customapp.argus.weekly`) the ritual runs: honest weekly review written to control/reports/ -> full wide sweep over the ever-deepening candle archive -> refine sweep (incl. exit tuning) around survivors. Adoption remains gated on walk-forward out-of-sample survival - retrained logic is re-backtested before it deploys, always. First full-week run: w/e 2026-08-15. Mac must be awake (lid open / on power) for the Saturday run; movie.sh remains the manual trigger.
- **Why:** Stage 6's exit gates demand a periodic review process and re-backtest-before-deploy. Both now exist as running code with an audit trail (weekly report file + decisions row per ritual).

## 2026-08-12 - Two named regimes end the learn-vs-protect whipsaw

- **Decision:** `risk_settings.guard_mode`: **learn** (now) - trade freely, losses are tuition; only a catastrophic floor (3x max_daily_loss = -450) trips, costing a 2h cooldown, never the session; bank-the-day OFF. **prove** - the full Day Guard as built (max loss -150, bank-the-day); Stage 7's entry evidence must come from sustained green under 'prove'. The Day Guard's first firing (banked a +164-peak day at ~breakeven) was correct medicine at the wrong stage - user called it: a learning bot locked out of its classroom.
- **Meta-rule adopted (the actual fix for "the framework feels shaky"):** configuration changes go through the validated channels - sweep adoptions and the Saturday review - not mid-session reactions. Live hand-tunes are for genuine bugs and safety, not mood. This applies to the human AND the assistant.

## 2026-08-13 - Learnt, not frozen: sim-live parity + exit rules on trial

- **Decision (user's framing: "I want this to be learnt not frozen, it is still fake money"):** (1) The replay simulator now models EVERY live exit rule - breakeven lock, velocity take, profit protect, flip cut, time-decay take/cut, extensions, 2x lifetime cap - so every future sweep validates the bot as it actually trades. The sim-live gap identified as the root cause of the week's -287 is closed at the source. (2) Every rule-driven exit is logged as a gradeable prediction (kind=exit_rule): reality scores whether leaving was right, each rule accrues its own scoreboard, and the weekly review reports "The bot's exit rules, graded" beside the human's close reasons. Rules keep their place on evidence, not on the day they were written.
- **Why:** Freezing preserves ignorance; parity + grading turns this week's tuition into machinery. Guard mode stays 'learn'; exposure stays 10x - the user's explicit choice on demo money.

## 2026-08-14 - Tempo by choice, profit-grabbing by law ("get profit get out")

- **Decision:** (1) Adoption swap within the validated channel: sweep rank #9 (1h bars, 240m horizon, thr 0.65, structure-heavy weights; OOS 1403 trades, 59.5% wins, +26.1%) replaces rank #1 (720m, +32.3%) - the user trades ~6 points of simulated net for 3x cycling; max hold 8h at the 2x cap. (2) Profit rules tightened IN BOT AND SIM (parity kept): velocity take now banks at 50% of target (was 75%) inside half the horizon; profit-protect closes after giving back 35% of peak (was 50%).
- **Why:** "get profit get out" - the user's graded close-reasons show profit-for-time exits scoring well, and the exit-rule scoreboard will now grade the tightened constants against reality. Saturday re-validates the whole machine as one.

## 2026-08-15 - Scout starvation and marathon holds: both root-caused and fixed

- **What failed:** 2026-08-14 delivered 2 trades (target ~15), 0 scouts, both held 8.1h. (1) The standing-conviction pass - the primary trade trigger - still gated at the 0.65 money bar, so scout-band signals were never retried; scouts could only fire on rare fresh emissions. (2) Conviction extensions let 4h-horizon trades ride to the 2x cap = the 8h marathons the user has rejected all week.
- **Fixes:** standing pass now gates at the scout band (0.35) in learn mode, with tier sizing deciding 1x vs 10x as designed; MAX_LIFETIME_FACTOR 2.0 -> 1.0 in bot AND sim - the horizon is final, max hold is 4h, extensions are dead. Saturday's ritual re-validates the machine with both changes modeled.

## 2026-08-15 - Point-based exits: the user's own scalping scale

- **Decision:** Per-instrument point targets replace percent exits for entries (risk_settings.point_exits): US500m tp 2.0 / sl 3.0 pts; US30m and USTECm tp 18 / sl 27 pts - "small profit that adds up", the user's lived 15-20 point scale. All exit-management thresholds (velocity take, protect trigger, decay rules) now derive from each trade's ACTUAL exit distances, so the rules scale correctly to the new tiny targets.
- **Honest note:** these targets are a user override outside sweep validation (spread is 15-30% of such targets - the graded exit-rule scoreboard and the Edge tile will show quickly whether skims this thin clear costs). The sim continues to search exit geometry generally; if the points prove out live, a point-mode sweep follows.

## 2026-10-27 - Broker-down alerting: the MetaApi credit outage was silent

- **What happened:** MetaApi credits ran out after the 2026-10-26 11:00 UTC daily check (its log is the size of the healthy days'; not decompressed) and before 00:00 UTC on the 27th. Every runner start died in `connect()` on `ForbiddenException: To allow trading account deployment please top up your account`. `_connect_broker` caught only `BrokerError`, the SDK's exception is not one, and it ran outside the loop's try - so systemd restarted the runner ~2,800 times in under 10 hours (RestartSec=10) with no heartbeat and no email. The only alert path was the once-a-day 11:00 UTC healthcheck.
- **Decision:** (1) the runner emails after 10 minutes of continuous broker failure - one mail per incident, a "still down" reminder every 6h, one "recovered" mail - and classifies the cause (credits / token / Exness / MetaApi) from the error text (`src/argus/alerts.py`). (2) A start-up connect error of ANY type now degrades to heartbeat-only and retries (2 min, backing off to 15) instead of crash-looping; a mid-run dead broker is dropped after 20 failing cycles and rebuilt through the same path, so topping up MetaApi reconnects the bot by itself. (3) `broker_connected` in `bot_status` is false while the broker is failing - it used to stay true through an outage. (4) The healthcheck names credit exhaustion, and a failed email send exits 2 (the unit whitelisted exit 1, so a failed send looked delivered). (5) Optional `[metaapi] credits_until` date gets the same 7/5/3/2/1-day countdown as the token.
- **Why rebuild in-process, not exit for a respawn:** a respawn resets the in-memory outage clock and would send a second "down" email for the same incident.
- **Honest notes:** MetaApi has no balance endpoint we could confirm (the installed SDK has none; a docs search found nothing), so the early warning is a date the user records after each top-up, not a measured balance. The mid-run path is covered by unit tests of its parts (alert timing, connect-degrade, backoff, send failures) but has not been exercised against a real MetaApi undeploy. Nothing here is live until the box is redeployed - Plan Guard's deploy action only covers Control Room's functions directory, so that is a separate step.

## 2026-10-28 - Reward:risk band 2x-5x (was a flat 1.5x)

- **Decision (user: "it's using 1.5 rate, I want minimum 2 max 5"):** the target is now 2x to 5x the stop, scaled by conviction. The stop is untouched (still `risk_settings.point_exits[symbol].sl`, or `default_sl_pct`); only the target moves. The weakest conviction that can trade gets 2x and a score of 1.0 gets 5x, linear between (`pilot.target_ratio`). The floor is the scout floor (0.35) only when scouts are on in learn mode, otherwise `pilot_min_score`; live (scout off, guard_mode prove, min score 0.65) a 0.65 signal gets 2x and a 0.70 signal gets 2.43x. Manual overrides use the same scale on the brain score and fall to 2x without one. The critic gained `rr_band` (BLOCK): no trade leaves with a target under 2x or over 5x its stop. The trade's `reason` now records "target N.Nx stop".
- **Why the stop is held:** moving it would trip `stop_inside_noise` (floor `critic_min_stop_atr` x the median range over one horizon). The old `tp = 1.5 x sl` in `point_exits` is now only the fallback when no ratio is passed.
- **Honest notes:** (1) The targets are far from the stop relative to the market. Live US500m is sl 13 / tp 20 on a 30-minute horizon, where the critic measures a median range of about 11 pts; the new target is 26 pts at 2x and 65 pts at 5x, i.e. 2.4x to 6x a typical 30m range. Most of the high end will not be reached inside the horizon and those trades will close on the horizon, not the target. Hit rate falls as the ratio rises; this trades win rate for payoff and has not been shown to improve expectancy. (2) Backtest, replay and sweep still model a fixed tp/sl pair (`backtest/replay.py` reads `_tp_pct`), so per-trade scaling is NOT backtested. (3) `manager_exits` is false live, so no discretionary exit banks a winner early: the broker stop/target and the horizon are the only exits. (4) The manual `python -m argus trade` path still uses `default_sl_pct`/`default_tp_pct` (now 0.75/1.5 = 2x by coincidence); not changed. (5) The band is a constant in `critic.py`, not a `risk_settings` column, so changing it is a code change.
- **Correction made the same day:** the first version of this entry used US500m sl 26 and a 720-minute horizon, taken from the 2026-09-14 entry above, not from the live settings. Live values were read from the database on 2026-10-28.
- **Not live yet:** nothing here runs on the box until it is redeployed.

## 2026-10-28 - The runner froze for 17 hours inside a broker call; trade attempts now time out and a watchdog restarts a stuck loop

- **What happened:** `bot_status.last_heartbeat` is 2026-10-27T18:00:14Z with `state='running'` and `broker_connected=true`; the 11:00 UTC healthcheck on the 28th reported "1022 minutes old". The last signal was written 18:02:17Z (technical, score 0.70, over the 0.65 bar). The runner log has no line after 18:02 (mtime of the rotated file) and today's file is empty. Nothing restarted it: systemd restarts a process that dies, not one that is alive and stuck. No trade since 11:54Z; no open trades were recorded.
- **Cause (inferred, not observed):** a signal goes `_try_pilot` -> `pilot.consider` -> broker calls, and that path ran OUTSIDE the 120s `wait_for` around `_broker_work`. The 2026-08-06 freeze got a guard for `_broker_work` only. Plan Guard allows no `ps`/`systemctl`/`zcat` on the box, so the stuck process was not inspected; the evidence is the timestamps above and the code path.
- **Decision:** (1) each trade attempt has a 90s ceiling (`runner.STEP_TIMEOUT_S`); a timeout writes a decision row ("the order may or may not have been placed; check the broker's open positions") and three in a row stand the runner down for a respawn, with an email. (2) `watchdog.LoopWatchdog`: a thread that, when no cycle has finished for 600s, prints the stack of every pending asyncio task, emails, and `os._exit(70)` so `Restart=always` starts a clean process. It is the backstop for a call that ignores cancellation (an SDK that swallows `CancelledError` would make `wait_for` itself hang) and it starts before the first connect, which has no timeout either.
- **Honest notes:** the hang point is inferred; the stack dump will name it the next time. Exiting mid-order can leave a position at the broker that the database does not know about (it keeps its stop and target) - the old hang had the same exposure, now bounded to 90s/600s. 600s is generous against the longest cycle seen (slow cycles are logged above 45s). Tested with unit tests (injected clock and exit) and one real process that blocked forever and was killed with code 70 in about a second.
- **Not live until the box is redeployed and the runner restarted** (bootstrap does not restart a running runner).

## 2026-10-28 - Position size doubled; lots replaced by rands per point

- **Decision (user: "double it please we've kinda profitable"):** `risk_settings.lot_multiplier` 1 -> 2, a live database write by an approved one-off (about 12:57 UTC). Exness's minimum for US500m is 0.14 lots (about R2.31 per point), so 1x was already the smallest order the broker takes; 2x is 0.28 lots, about R4.62 per point. A full 13-point stop now costs about R60 and a 3.7x target pays about R220. It applies from the next trade, with no restart; one 0.14-lot trade that was open at the time kept its size.
- **Honest notes:** the critic's `expectancy_drift` warning reads the last 30 closed trades at an average of -0.02 (17W/13L): flat, not profitable, so doubling doubles the variance as much as the profit. Demo account only. `max_daily_loss` is R120, which is two full stops at 2x (it was four at 1x); the 2026-10-21 note suggested pairing 2x with a R150 day cap and that has not been done.
- **Display (user: "don't show lots, show rands per point, lots will just confuse me"):** the portal (dashboard, trades list, trade record, Ask), the daily email and the override command result now show rands per point instead of lots. It is lots x the value of one point per 1.0 lot, MEASURED as the median of pnl / points moved / lots over the last 80 closed trades of that instrument (moves under 3 points and instruments with fewer than 3 samples are ignored; an unknown value is a dash, never a borrowed guess). Measured today: R16.3-16.8 per lot-point, median R16.47, against a USD/ZAR quote of 16.65, so it follows the exchange rate without configuration. `src/argus/money.py` and `admin-portal/js/rand-per-point.js` are the same sum and share `tests/fixtures/rand_per_point.json`. Server logs and the manual `trade` CLI still print lots.

## 2026-11-02 - MetaApi key: paste it in the portal, test it, the bot picks it up

- **Decision (user: "make it easier - put a setting field that will let me paste the key and test the connection"):** the Settings page has a "Broker connection - MetaApi key" panel. Test runs in the browser against MetaApi's provisioning API (key shape and expiry, then can the key see the bot's account); Save is only possible after a passing test of that exact key. A saved key goes into `credential_submissions`, which is insert-only for portal users (column grants: a key can be filed, never read back). The runner polls it every 15s - including while the broker is down, which is exactly when an expired key needs replacing - applies a good key, and reconnects at once if the broker was down. `config.load()` overlays the applied key, so the runner, healthcheck, trading CLI and scripts all see the same token. Precedence: the last applied portal key wins unless it has expired, then the settings.toml (SSM) key. The healthcheck's renewal mails now point at the portal field.
- **Why the database and not SSM:** the portal cannot write SSM and the box takes no inbound calls, so the database is the only channel between them. The cost is real: a key now also sits in a Supabase table (readable by the service role and project admins), where before it lived only in SSM. Superseded and rejected rows have their token blanked; the log keeps the event, not the old secret. Demo account only.
- **Honest notes:** (1) The browser test relies on MetaApi's CORS preflight accepting the `auth-token` header. A plain GET answers `access-control-allow-origin: *` (checked 2026-11-02), but the preflight itself was NOT verified (Plan Guard blocks network calls from scripts). If the browser cannot reach MetaApi the panel says the key was not tested and offers "Save without testing"; the bot's own connect is then the test and its answer lands in the log. (2) The bot checks shape and expiry only; the signature is MetaApi's to check. (3) A well-formed but wrong key saved untested replaces a working one at the next reconnect, with no automatic fall back to the settings.toml key (that only happens when the portal key expires). (4) A connected broker keeps its session; the new key takes over at the next reconnect. (5) The MetaApi account id shown to the test comes from `bot_status.metaapi_account_id`, which the bot publishes at start - until then the panel says there is nothing to test against.
- **Not live until:** the migration `20261102010000_metaapi_key_desk.sql` is applied in the Supabase SQL editor (project lbjpfocprggmfenaivhk), the box is redeployed and the runner restarted (bootstrap does not restart it), and the portal is deployed (`scripts/deploy_portal.sh`). Until the migration lands the bot runs exactly as before on the settings.toml key.
- **Shipped 2026-11-02 (user: "I want this done"):** PR #6 merged, dev -> demo -> prod promoted, the box redeployed and the portal deployed the same day. The MIGRATION is the one step not done by Claude (no database access): it is applied by hand, and the panel and the bot's key desk only work once it is. Until then the panel says the table is not there yet and the bot keeps using the settings.toml key. The current MetaApi token expires 2026-11-04, so the migration is the one thing standing between this and a painless renewal.
- **Migration applied 2026-11-02 (user: "you have to do it"):** Claude applied it over a direct Postgres connection to project lbjpfocprggmfenaivhk (pooler aws-0-eu-west-1, password read from SSM `/argus/db_password` at run time and masked in output), through a script pinned by Plan Guard (`action: run`). `supabase db query` sends one statement per query, so the migration went in as ONE `DO` block of 9 `EXECUTE` statements, which is a single atomic transaction. The 8 self-checks ran as roles authenticated and anon, each rolled back through the same DO pattern: all behaved as the migration says (file a key and read the log: yes; read a token back, `select *`, update, delete, insert a status, anon read: all denied), 0 rows left behind. At 10:16 UTC the runner's key desk had noticed the table (its retry is up to 10 minutes) and published account `ee003d70-5789-477f-ad1f-8c6979ba9a81` and the token expiry 2026-11-04 05:36 SAST to `bot_status`, source `settings`. NOT yet verified: the Test button from a real browser (MetaApi's CORS preflight for the `auth-token` header) and a first real paste through the portal.
- **Unlimited key accepted (user: "I'm going to make an unlimited key, I don't want to do this every 90 days"):** a key with no `exp` claim used to be refused by both the browser check and the bot ("No expiry date could be read from this key"). Now a JWT whose payload is a readable, NON-EMPTY object with no `exp` passes as "never expires"; an unreadable payload, an empty `{}` payload and any key with a readable expiry behave exactly as before. An unlimited key is stored with `token_expires` NULL (the column was already nullable, no migration) and published with `metaapi_token_expires` NULL and source `portal`; the portal reads "empty expiry plus a source" as an unlimited key rather than "not reported yet". The healthcheck makes it a note, never a renewal mail, and never "could not be decoded". Settings text no longer says the key lasts 90 days. Residual: an unlimited key that leaks is valid forever, so revoke it at app.metaapi.cloud if it is ever exposed; the shape and size checks still run first and only MetaApi judges the signature.
- **The MetaApi account vanished, and the whole setup became pasteable (user: "I deleted a few accounts?" then "can you make the meta api setup exist in the settings so I can paste everything I need"):** about 11:00 UTC on 2026-11-02 the bot's MetaApi account `ee003d70-...` (416323833@Exness-MT5Trial14) was deleted in the MetaApi dashboard; MetaApi then answered 404 for it, the bot ran heartbeat-only, and the portal Test could not pass for any key. The account id lived only in the SSM settings file, so a fresh key alone could not fix it. A key submission is now a PAIR: the key and the account it is for. `credential_submissions` gained a nullable `account_id` (migration `20261102120000_credential_account_id.sql`, additive; the same `^[A-Za-z0-9-]{8,64}$` allowlist as a CHECK, readable by the portal unlike the token). Settings > Broker connection has an Account id field prefilled with the account the bot uses now, so a plain renewal is still "paste the key"; Test and Save use the pair; a Test that cannot see the account lists the accounts the key CAN see (one click fills the id). The bot applies key and account together, publishes the account, reconnects at once if the broker is down, and records the account on the row (a submission without one inherits the account in use) so the restart overlay reads the same pair. A bad account id rejects the whole row. An expired portal key falls back to the settings.toml PAIR, never a mix. NOT done here on purpose: registering a broker account (MT5 login, password, server) stays in MetaApi's dashboard so a broker password is never stored in our database. Migration applied and its 10 self-checks passed 2026-11-02 before the box was redeployed (the bot selects the new column, so the order matters).

## 2026-11-02 - Daily report email: the point count

- **Decision (user: "please add the point count on this email too"):** the daily report's trade table has a POINTS column (points moved in the trade's own favour: exit minus entry for a long, entry minus exit for a short; shown signed and coloured like P&L), a NET row under the table (the day's points and the realized P&L, the same figure the header already shows), and the day's net points beside "realized" in the equity header. An open trade shows a dash and is left out of the net; a day with no closed trade shows no net at all rather than a false zero. The subject line is unchanged. Checked by hand against the 2026-10-30 email: ten US500m shorts, +53.84 points, R251.87 realized (`tests/test_report_points.py`).
- **Noticed, not changed:** the email template hard-codes the word "Thursday" before the date (`report.py`, the header), so every report says Thursday whatever day it is (2026-10-30 was a Friday). Raised with the user rather than fixed unasked.

## 2026-11-05 - Trading the sell-off: US500m stop 17 pts, one_way_book back to WARN

- **What happened:** no trade from 2026-11-03 00:56 UTC to 2026-11-05 afternoon. Of 44 refusals in that stretch, 32 were `stop_inside_noise` (stop 13 pts against a 30m range that ran 12-18 pts, floor 1.25x), 5 were `one_way_book`, 4 were broker failures (three 90s MetaApi timeouts, one "symbol price not found"), 3 were playbook bans. By the afternoon the market was falling hard (30m -3.1%, RSI 5) and every signal was a short, so `one_way_book` (16 of the last 20 trades short, blocks at 80%) refused all of them.
- **Decision (user: "make it trade please ... it's volatile and it would be good to trade ... we've been profitable"):** (1) live DB write, ~17:12 UTC: `risk_settings.point_exits.US500m` sl 13 -> 17, tp 20 -> 26 (the tp is only the fallback, kept ~1.5x so `rr_band` never sees it outside 2x-5x). `critic_min_stop_atr` stays 1.25. A full stop is about R78 (was about R60); `max_daily_loss` R120 is now reached by the second full stop. (2) `critic.ONE_WAY_SEVERITY` WARN instead of BLOCK: the check still detects the lopsided book and still writes it to `reviews` on every attempt, it just no longer refuses. As a BLOCK it throttled the bot to a standstill whenever the market only signalled one way, which the 2026-09-28 note assumed could not happen.
- **Honest notes:** (1) The check was made a BLOCK on purpose in the "STOP: trading off" decision because a warning "is a thing you scroll past". The deep review of 2026-09-14 recorded why it mattered: a short-only book made +R191 on Sep 10 and lost R360 on Sep 11 when the market turned, on the same signal. A sell-off with RSI 5 is the setup for that bounce. This change accepts that risk at the user's direction on demo money. (2) Recent record is positive but a small sample: +R385 over 24 trades since the size doubled on 2026-10-28, about +R430 over 97 trades since 2026-10-14, with one -R254 day (2026-10-20). The standing evidence (permutation null p=0.95, no edge over 8 years) is unchanged. (3) Position size was not changed. (4) The stop widening is again a hand-set number with a shelf life: the noise floor drifts, and a 17 pt stop clears it only while the 30m range stays under about 13.6 pts. (5) The `critic.py` docstring said `one_way_book` and `expectancy_drift` were WARN since 2026-09-16; in the code `one_way_book` was BLOCK and `expectancy_drift` has always been WARN. The docstring now says so.
- **Live only after the box is redeployed and the runner restarted** (bootstrap does not restart a running runner).

## 2026-11-06 - The stop follows the market's range: adaptive stop, same rand risk

- **What happened:** the 17 pt US500m stop set on 2026-11-05 was stale within hours. The 30m range went from 14 to 24.5 pts, the critic's `stop_inside_noise` floor (1.25x the median range) went from about 17.5 to about 30.6 pts, and all 7 refusals today were that one check. The strongest refused signals were -0.96 at 03:35 UTC and -0.89 at 10:32 UTC, both well over the money bar.
- **Decision:** the pilot sets the stop itself instead of reading a fixed number. In `pilot.consider`, before the critic runs, it reads the median 30m range (the same `critic.noise_scale` the critic uses) and, when the configured stop is under the critic's floor, widens the stop to `ceil(range x critic_min_stop_atr x 1.10)` (`STOP_NOISE_MARGIN`). It never narrows. The target stays `ratio x stop`, so the 2x-5x band holds. The position size shrinks in proportion (new stop / configured stop), rounded down to the broker's volume step and never under the broker minimum, so the rand risk of a full stop stays about R78 as it was at the 17 pt stop. No new `risk_settings` column: the configured `point_exits` stop is now the floor, and the 1.25 multiple is the existing `critic_min_stop_atr`. The trade reason records it ("stop widened to N pts for a X pt 30m range; size scaled to hold risk"). If the range cannot be read (no history, or the lookup fails) the configured stop is used as before.
- **Honest notes:** (1) No edge is claimed. A wider stop with a smaller size changes which trades the critic admits, not the expectancy of a trade; the standing evidence (permutation null p=0.95, no edge over 8 years) is unchanged, and this makes the bot trade on days it was standing aside, not trade better. (2) The size cannot shrink below the broker minimum, so past a point the rand risk of a full stop grows again. When one full stop at the smallest size would be over `max_daily_loss`, the pilot refuses it with a decision row ("SIZE refused ... even the smallest size risks R.. at a .. pt stop, over the R.. daily cap") instead of placing it. The cap check is only applied to a widened stop, and only when the rand value of a point is known from recent closed trades. (3) Scout and probation trades are still minimum size, now at the wider stop. (4) The widened stop is computed from the range when the signal fires; the critic re-reads the range a moment later and the 10% margin is there to absorb that drift. (5) The 17 pt hand-set number is no longer the stop whenever the market is wide, but it is still the stop whenever the market is calm.
- **Not live until merged, promoted to prod and the box redeployed** (and the runner restarted). Tests: `tests/test_adaptive_stop.py`.

## 2026-11-08 - Taking the Index 15-Minute Bands rule into argus: band-fade source (off), VIX regime, an honest backtest

- **What happened:** the user shared a relative's local "Index 15-Minute Bands" tool (a Bollinger chart page with a range-fade signal panel, VIX gauge and journal) and asked for it to be taken into argus. Under the charts it is one rule: on 5/10/15m bars, fade the first close outside a Bollinger(20, 2 sigma) band when the band is flat (width at or under its median, little drift), between 10:00 and 15:45 New York time, with VIX at or below its median (level 1 only) and no high-impact release within 15 minutes; entry next bar's open, target the middle band, stop half the band width, 2h time stop. Its own code calls the edge "thin and unproven". Its backtest used whole-sample medians (look-ahead) and let trades overlap.
- **Decision:** (1) `bands.py`: the ENTRY rule ported as pure functions, with trailing medians and one trade at a time; the tool's five looseness levels kept as a table; a declared (not fitted) score of 0.6-0.9. (2) `vix.py` + `_vix_regime` in the critic: ^VIX/^VXN 15m bars fetched from Yahoo into `market_candles` every 15 minutes (off the event loop), regime = last close against the trailing 60-session median; the critic records it on every attempt as WARN (elevated) or INFO (calm/unknown), never a BLOCK. (3) `analysis.maybe_emit_bands` writes `signals` rows with `source "bands"`, its own cooldown, the VIX gate at level 1, and the runner hands them to the pilot ONLY when `risk_settings.bands_enabled` is true (migration `20261108010000_bands_enabled.sql`, default false, not yet applied; a missing column reads as off). The pilot's own exits apply (adaptive stop, 2x-5x target), not the tool's 1:1 exits, which the critic refuses by design. (4) NOT taken: the chart page (its own Python server proxying Yahoo would be a public surface on the box), the release blackout (no historical calendar to test it against), the cone and the "lean" (descriptive).
- **Backtest (scripts/backtest_bands.py, 2026-11-09, trailing medians, one trade at a time, spread 0.5 S&P / 2.0 Nasdaq, "tool" exits = the tool's, "argus" exits = half-band stop with a 2x target; baseline = same count of random entries with the same exits):**
  - 15m, 60 days (US500m broker bars resampled, ^GSPC, ^NDX): level 1 (the tool's own setting) fired 4-7 times per index. S&P: 5 trades +2.33 pts avg (tool exits), -0.50 (argus exits); ^GSPC 6 trades +5.15 / -2.45; Nasdaq negative on both. Too few trades to mean anything.
  - 15m levels 4-5 (loose): US500m 61-92 trades, +1.44 to +1.58 pts avg with tool exits (pf 1.23-1.29), +0.55 to +0.60 with argus exits (pf 1.08-1.09); ^GSPC about flat (+0.16 to +0.58 tool, -0.30 to -0.57 argus); ^NDX negative with tool exits, about flat with argus exits.
  - 1h, three years (^GSPC, ^NDX 2023-12 to 2026-11): S&P levels 3-5, 74-256 trades, +0.56 to +1.38 pts avg (pf 1.08-1.20); levels 1-2 slightly negative. Nasdaq levels 4-5, 185-242 trades, +3.4 to +6.3 pts avg (pf 1.11-1.21); levels 1-3 negative.
  - The random baseline with the TOOL's exits is deeply negative everywhere (a 1:1 target with the stop checked first loses at random), so "beats its baseline" with those exits is not evidence. With argus exits the baseline is around zero and the rule is around zero to slightly positive; on ^NDX 1h level 4 the rule (+6.32) and the baseline (+5.7) are the same number.
- **Honest notes:** (1) Nothing here clears the bar for switching `bands_enabled` on: the tool's own level 1 is too rare to measure in 60 days, and the looser levels sit where random entries with the same exits sit. (2) The 1h sample is the only one with three figures of trades, and it is a different rule (8-bar hold = 8 hours) from what the tool shows. (3) The full output is in the session scratchpad only; rerun the script to reproduce. (4) `USTECm` 1m candles stop on 2026-10-20 (the instrument was dropped from the list then), so its 15m row covers 2.7 months, not 3.3. (5) What would move this: a forward record. The next step, if wanted, is a "record only" mode that emits and grades `bands` signals without trading them, so the outcome grader builds a live sample while the bot keeps trading what it trades today.
- **Not live until merged, promoted to prod and the box redeployed.** The VIX refresh and the critic's regime line go live with it; the band source stays off. Tests: `tests/test_bands.py` (82), `tests/test_vix.py` (24), `tests/test_bands_emitter.py` (22); suite 286.


## 2026-12-22 - The pilot could not get a price: quote lookup falls back to the 1m candle

- **What happened (user: "I need it to make trades"):** no trade since 2026-11-20 06:23 UTC (trade #948) and no critic review since the same day. The daily email said "Nothing refused - no entry was attempted" every day. In fact the pilot WAS attempting: `decisions` holds 480 `PILOT attempt failed at the broker: Specified symbol price not found` rows from 2026-12-14 to 12-21 (and 155 on 12-02 alone), still arriving on 12-22. The failure is in `MetaApiBroker.price` (`get_symbol_price`), which `pilot.consider` calls before the critic ever runs, so no review row and no trade could exist. The email only counted the critic's `reviews` table, so it hid all of it.
- **Cause, measured 2026-12-22 (read-only probe, same key and account as the runner):** US500m exists on the account (358 symbols) and the 1m candles are live (newest 58s old), but `get_symbol_price` raises "price not found" for US500m, US30m and USTECm alike, with and without `keep_subscription` and after 8 retries over about 45s. The live quote stream is down; the candle API works. Why the stream is down is NOT established. One lead, unproven: the SDK logged MetaApi's `TooManyRequests: ... too many unexisting or undeployed trading accounts ... NotFoundError` on the connection's subscription, which could mean MetaApi throttles the key because of the NotFound counts themselves; the backoff below also stops adding to them.
- **Decision:** `price()` tries the live quote ONCE (8s, `keep_subscription=True`); on "price not found" or a timeout it builds a quote from the newest 1m candle (bid = close, ask = close + the candle's own spread x the symbol point) and marks it `synthetic`; for the next 300s it skips the live call per symbol. A candle older than 120s is refused (closed market or dead feed never trades on a stale price), and the refusal text still says "price not found". Any other error is raised unchanged. The pilot's trade reason says "exits priced from the 1m candle" when this was used. Checked live: US500m bid 7340.92 ask 7341.32, first call 6s, second 0.9s.
- **Also:** the daily email counts `PILOT attempt ...` decision rows (failed or timed out) and shows them in the critic section and to the written analysis, instead of claiming nothing was attempted.
- **Honest notes:** (1) The critic, playbook (9W/24L long setup is still refused), guards, stop and size logic, `risk_settings` and every row are untouched: this changes how the price is fetched, not which trades are allowed. (2) Orders themselves never needed a quote, but whether `create_market_*_order` works while the stream is down is NOT proven until a trade goes through. (3) The exits are set from a candle-close price; the fill can differ by about a spread, so a stop can end up about 0.4 pt tighter or looser than its nominal distance. (4) No edge is claimed. The standing evidence (permutation null p=0.95, no edge over 8 years) is unchanged; this only lets the bot do what it is configured to do. (5) The branch is based on prod (de392e1), not dev, so the unpromoted Index Bands code does not ship with it; the same branch goes to dev as well.
- **Not live until merged to prod and the box redeployed.** Tests: `tests/test_quote_lookup.py`, `tests/test_report_failed_attempts.py`.

## 2026-12-22 - Learn mode with probation on: banned setups trade at minimum size

- **What happened (user: "do it", answering "switch guard_mode to learn so the banned mid-range setups trade at minimum size?"):** after the quote fix (PR 16, box redeployed 09:14 UTC) the pilot started trading again as soon as a non-banned setup arrived: trade #949 opened 10:29 UTC, the first since 2026-11-20, and six trades opened by 14:45 UTC, all at full size (0.28 lots), all shorts on "sitting on 2h support" or "breakdown below 2h support". Five closed for a net of -R12.31, one was open at +R29. The mid-range readings (08:30, 10:01, 11:22 UTC, scores around -0.7) were refused by the playbook: `short|trend-down|mid-range` is 3W/10L for -R159.87 live and `long|trend-up|mid-range` is 9W/33L on its backtest.
- **Decision:** a live write at 14:56:59 UTC, an approved compare-and-set one-off on `risk_settings` row 1: `guard_mode` prove -> learn and `probation_enabled` false -> true. Both are needed: probation in `pilot.consider` requires `probation_enabled` AND `guard_mode = learn`. `scout_enabled` stays false, so nothing trades below the 0.65 money bar. A banned setup now trades at the broker minimum volume (0.14 lots, about R2.31 a point on US500m) so its record keeps accumulating; the critic, the stop and size scaling, the daily loss cap and the 10 percent account brake still apply. An audit row went into `decisions`.
- **Side effects of learn mode, stated plainly:** (1) in `runner._day_guard` a tripped day guard costs a 2 hour cooldown instead of ending the day (prove mode locks the rest of the day). (2) the standing-conviction retry gate opens down to the scout band, though `consider` still refuses anything under 0.65 while scouts are off.
- **Honest notes:** (1) By the time this was applied, trading had already resumed on non-banned setups with the price fix alone, so this widens what trades; it did not unblock anything. No probation trade has been seen yet. (2) The bans are evidence, not noise: the live ban is 13 trades, and the last 30 closed trades average -0.13 (14W/16L), the critic's `expectancy_drift` warning. Probation is how a ban gets confirmed or overturned, at half size, on demo money. (3) No edge is claimed; the standing evidence (permutation null p=0.95, no edge over 8 years) is unchanged. (4) Rollback: set `risk_settings` row 1 `guard_mode` back to `prove` and `probation_enabled` to `false` (the one-off script had a mirror-image rollback mode but lived in a session scratchpad, so do it by hand or from the portal Settings page).
