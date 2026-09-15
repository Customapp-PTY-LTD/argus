# Verdict

**There is no edge in this signal, and the record proves it rather than merely failing to show it.**

The live config, replayed on 120 shuffled copies of the real hourly returns (same distribution, same fat tails, every trend and run destroyed), was beaten by 81 of the 120 shuffles. p = 0.68. The real result (+13.2%) sits *below* the null mean (+24.8%, z = −0.51). A momentum signal with edge must beat shuffled data decisively, because the shuffle removes exactly what it feeds on. This one did worse on real order than on no order. The 0.65 threshold is cleared by pure noise 44% of the time (noise median |score| = 0.61). Eight sequential walk-forward folds sum to +3.1% with four negative (fold mean +0.39%, SE 2.4%, t ≈ 0.16). The earlier "+18.2% out-of-sample" is the maximum of 6,831 draws on one 30% holdout, produced by an engine whose zero-information baseline is +25%, not zero.

The MFE/MAE data says the same thing from the other side: median MFE 0.37R against median MAE −0.33R are mirror images, which is the fingerprint of an entry with no directional information. 11.8% of trades reached 1R, 2.2% reached 2R, and two of the three trades above 2R were gaps through a 27-point bracket, not harvestable moves. Exit tuning multiplies expectancy; here the multiplicand is zero.

The one change with positive expected value is `kill_switch: true`. What follows is the evidence for that, the loss-minimising configuration if you overrule it, and the specification for what would have to be true before the next system is allowed to place an order. Nothing in this pack supports a fast path to profitability, and I am not going to invent one.

---

## 0. What the 140 trades actually measure

The pack lists 140 trades; the excursion summary counts 136 because four sub-minute stop-outs never got a 1m candle. Those four are all losers (−R244.53 together), so the true window net is **−R1,005.94**, not −R761.41, and the summary's MAE figures are flattered.

| Regime | Dates (UTC) | Trades | Net ZAR | Win rate | What it measures |
|---|---|---|---|---|---|
| Frozen brain, inverted 18/27-pt brackets, US30m at **0.5 lots**, US500m at 0.14 | 09-07 09:28 → 09-09 11:13 | 94 | −605 | 57% | "Always short, every 15 minutes, during a down week." Score printed −0.71 / −0.52 on every ticket. Measures a constant. |
| Live brain, 60-min horizon, ATR stops sized for 12h | 09-10 00:05 → 09-11 09:00 | 41 | −320 | 37% | A 12h-scale stop observed for 1/12 of its horizon |
| Live brain, 720m horizon, manager still on, cooldown not yet 720 | 09-13 22:36 → 09-14 16:13 | 5 | −81 | 3/5 | n = 5 |
| **Current config** (both settings blocks changed 09-14 10:58) | — | **0** | — | — | Nothing |

Equity: 10,000 → 8,916.84 (−10.8%). Peak was 10,710.07 on 09-08 06:12, so the true drawdown is **−16.7%**, already past the 10% `max_drawdown_pct`. The stored `equity_peak` of 9,590.17 looks like a reset at the thaw; against that the drawdown is −7.0% with R286 of room. Either way the rule is about to do what I'm recommending.

US30m produced −R780 of the −R1,006 (77.5%). The frozen-era 0.5-lot US30m book alone was −R547 (54%). That is one instrument, one sizing accident, one fossil signal.

Five config regimes in eight trading days means no regime has n > 46 and the live config has n = 0. Every conclusion drawn from the live record is about a system that no longer exists. The only samples large enough to say anything are the backtest ones (1,467 trades, 120 shuffles, 8 folds), and they say no.

---

## 1. Is there an edge?

### 1a. Permutation null — the finding that decides everything

```
real_net_pct   13.218   (1,467 trades, WR 0.593)
null_mean      24.849   null_sd 22.845   null_p95 66.468   null_max 105.837
n_null_beating_real 81/120   p = 0.6777
```

Three things to take from this, in order of importance:

1. **The real ordering of the market was worth nothing to this signal.** Real is at the 32nd percentile of noise. If the four components extracted any continuation information from the sequence of bars, real would sit in the null's right tail. It sits left of centre.

2. **The engine's zero-information baseline is +25%, not 0.** Shuffling preserves the period's mean return; US indices rose over the ~2-year sample; the four components lean long on a rising series; a long-leaning trade set collects 12 bars of drift per trade. That is beta, obtainable by holding the CFD (minus swap). It may also be partly an engine artefact — check whether a bar that touches both TP and SL is resolved as TP. Either way, **every sweep number you have ever looked at (+18.2%, +26–32%) was produced on this engine and never compared to this baseline.** They were sub-noise on the day they were reported.

3. The one legitimate refinement — a demeaned, block-bootstrap null (24-bar blocks, 500 sims) that preserves volatility clustering — makes the null *harder* to beat, not easier. Use it for the next system; it cannot rescue this one.

Data-integrity flag: `config_under_test.horizon_minutes: 12`. The trade count (1,467 on 30,607 bars with a 12-unit cooldown) is only consistent with 12 *bars* = 720 min, so this is a label bug, not a wrong test. Rename it. If I'm wrong and it really ran 12 minutes, re-run — but the score null and the rolling folds do not depend on horizon and already close the case.

### 1b. Score null — the threshold is not a filter

Median |score| on shuffled data 0.61; 44.1% of noise windows clear 0.65. Live scores ran −0.42 to −1.00, entirely inside the noise range. The composite is a saturating sign-average: it printed "strongly bearish" on an EMA20/EMA50 gap of −0.056%. Three of the four components (EMA gap, RSI, ROC) are transforms of the same five days of the same price series and agree by construction; the fourth ("sitting on 2h support") is where price is in its range, which in a downtrend is near the bottom. Four votes from one voter. No threshold on this number separates signal from noise because the number does not encode any.

### 1c. Rolling walk-forward — unstable, not marginal

Folds: +9.85, −0.68, −11.71, −2.31, +5.24, +1.86, +5.48, −4.61. Sum +3.12%. Mean +0.39%, SD 6.77%, SE 2.39%, **t = 0.16**. Four of eight negative. Fold win rates run 53–64% and are uncorrelated with fold sign — fold 4 has 59% WR and loses, fold 8 has 54% and loses, fold 3 has 54% and loses 11.7%. Win rate is a property of the bracket geometry, not of the edge, and you should stop reading it.

### 1d. Which is wrong, the sweep or the validation — and why

The sweep, on four independent grounds:

- **Selection.** 6,831 configs scored on the same 30% holdout means the holdout was the training set for the selection step. A single random config on ~740 holdout trades has a standard deviation of roughly 15–18% on this engine. The expected best of even 50 effectively-independent configs is ~+2.8σ ≈ +45%. Neither +18.2% nor the 08-13 sweep's +32.3% clears the bar that selection alone sets.
- **Baseline.** The sweep compared to zero. The engine's noise baseline is +25%.
- **It never asked the momentum question.** Only the shuffle tests whether *order* matters. The sweep tested whether some weight vector fit the past.
- **Instability.** The rolling folds show the return flips sign across regimes; a single split cannot see that.

Two smaller points. The live weights (0.25 × 4) are not the sweep's winner ([0.25, 0.25, 0.40, 0.10]); the sweep wanted structure nearly off, and structure is the component that pushed most live scores over the bar. And every one of the 25 sweep rows shown carries the verdict "out-of-sample edge", including a 15m-bar config with 38% win rate on 60 trades — that field is a label, not a test.

### 1e. MFE/MAE — entry versus exit

Your rule was: routinely reach 2R and get closed for less → exits are the problem; rarely reach 1R → entries are the problem. Result: 2R reached by 3/136 (2.2%), 1R by 16/136 (11.8%), and in the live-brain era 1/46. **Entries.**

The excursion tool has a censoring problem that cuts both ways and that you need to know about: MFE over the *actual holding window* is capped by the exit itself. Frozen-era trades were closed at TP = 0.67R, so their MFE could not exceed 0.67R except by a spike inside the closing bar. Sixty-minute-era trades used a 12h-scale R over a 1h window, where a random walk covers ~1/√12 ≈ 29% of its 12h range — median MFE 0.20R is what noise produces under that ruler. The uncensored version — a fixed 720m forward window for every signal, taken or not — is the decisive test and you have the 1m candles to build it (§2, change 3).

Within the censoring, though, the *comparison* is clean because MFE and MAE are censored identically:

- Overall: median MFE 0.37R, median MAE −0.33R. Symmetric.
- Live-brain era (46 trades): median MFE **0.20R**, median MAE **−0.33R**. Adverse beats favourable.
- Strongest-conviction trades (|score| ≥ 0.80, n = 15): 9W/6L, net **−R114**. Conviction did not predict outcome.
- The 2R club: 112 pts (4.0R) on the Labor Day Monday session held 18h and eventually closed at the 17-pt TP after the price retraced the whole move; 79.9 pts (2.96R) in a single one-minute bar; 51 pts (1.89R) on a fossil signal. Two spikes and one trade.
- The one genuine "we left early" in the record: USTECm 09-14 07:56, MFE 103.5 pts (0.54R), closed by the manager at +5.8 pts. One trade, and it never reached 1R.

What the exit machinery *did* do wrong is measurable in the frozen era, with the caveat that it is measured on a constant entry in a down week: US30m went 28W/17L (62%), average win R94.49, average loss R187.78, payoff 0.50, breakeven win rate 66.5%, expectancy −R12.15/trade. Fourteen of the 28 winners were closed below 75% of the 18-pt target by the manager's profit-protection (six below 28%); at target they'd have made R4,032 instead of R2,646 — R1,386 unharvested on a book that lost R547. That is a real defect and it is already fixed (`manager_exits: false`). It also cannot make a signal-free entry profitable: with the current 1.5:1 geometry a coin-flip entry has a ~40% win rate and the same zero expectancy before costs.

The most instructive stretch is 09-11 03:48–09:00 UTC: 17 trades, 1 win, **−R502.52 (5.3% of the account) in five hours**, all shorts, scores −0.42 to −0.85, RSI 22–62, "sitting on 2h support" on 12 of them, while the Dow rose 52,171 → 52,404. The composite saturates *after* a move (09-10 13:47: "30m −1.04%, RSI 22, score −0.84") and then keeps firing in that direction at a horizon where index moves mostly mean-revert. On 09-10 the drop continued for twenty minutes and the cluster made +R163; on 09-11 and 09-14 it didn't, and those are the days that decided the week.

### 1f. Hold time is an outcome

Frozen era: 1–20 minutes, because 18/27-pt brackets on the Dow are inside a single minute's range. Sixty-minute era: ~1.0h, because the time exit fired. 720m era: 2.6–12h. Hold time tracks the config regime exactly. Anyone who reads "the 18h hold won +135, the 12h hold lost −51" is reading the settings file, not the market.

---

## 2. Highest-leverage changes

**1. `kill_switch: true` (equivalently `pilot_enabled: false`).**
Expected effect: the bleed rate goes from ≈ −R125/trading day (−R1,006 over eight sessions) to zero. This is the only change in the pack with positive expected value, because every other change has expectancy ≤ 0 on this evidence and consumes drawdown budget you will want for whatever comes next.

**2. Convert the live loop into a shadow logger.** Orders off; for every hourly close on US500m where |score| ≥ 0.65, record the score, all four component values, and then the *uncensored* 720m forward MFE, MAE and close-to-close return from the 1m candles. Cost: R0. After 60 trading days you'll have ~100–200 signals in both directions (assuming the market gives you both), and one table answers the question this record can't: does sign(score) predict the sign of the 720m forward return, and by more than round-trip cost?

**3. Tonight, offline, on the 30,607 bars already in the validator: per-component quintile → mean 720m forward return.** Four components × five buckets, twenty numbers. If no component is monotone, the composite is dead and no weight vector saves it. If one is monotone with the *opposite* sign (RSI and structure are the candidates — "RSI 22 at support" is a mean-reversion long setup in most 12h index studies), you have a hypothesis worth a proper study — but a hypothesis, not a system.

**If you overrule me and keep orders on**, understand it as loss-minimisation, not profit-seeking:
`instruments: [US500m]`; lots 0.10 if the broker's volume step allows it (R83 = 0.93%), else accept 0.14 = 1.31%; `pilot_min_score: 0.90` (cuts frequency; noise still clears it some of the time — run the score null at 0.85/0.90/0.95 to see where, if anywhere, noise stops); `max_trades_per_day: 1`; `max_daily_loss: 120`; manager off; cooldown 720. Expected P&L: friction of ~R1–2 per trade on US500m at min lot (spread ≈ 0.5 pt), plus a random walk with ~R110 steps. Over 60 trades that walk has a ~1-in-3 chance of breaching the 10% drawdown kill and a ~1-in-3 chance of being up R500+ purely by luck. The second outcome is more dangerous than the first.

---

## 3. What to stop doing

- **Trading US30m.** Widest spread relative to bracket (≈2.5–3 pts against an 18-pt target = 14–17% of every win), largest min-lot risk (R170 at the 720m stop = 1.9%), 77.5% of the loss. Instrument list already says US500m only; make it permanent.
- **Multiplying lots.** `lot_multiplier: 8` on a min-lot account is how a 0.05-lot position becomes 0.5. At 0.5 lots US30m the notional was R419k — 42× the account — on a 27-pt stop.
- **Re-entering within minutes.** 45 US30m trades in two sessions. The 720 cooldown now handles it; confirm it is enforced globally and per-instrument (it was not before 09-14: 15-minute re-entries all week, three concurrent positions on 09-11, entries at 00:05 UTC outside the 07:00 window).
- **"Learning volume" and "testing its own ban."** Scout and probation trades spent spread to feed a learner (`learn_weights`, `self_tune`) on a target that clears its threshold 44% of the time on noise. The learner would learn noise. Off, and delete the code paths.
- **Sweeping.** 6,831 configs on one holdout is the machine that manufactured the false edge. Pre-registered single hypotheses, ≤ 20 configs total, every one logged, judged against a permutation null.
- **Reading win rate.** 62% lost R547. 59% is noise. Fold win rates of 54–64% include the losing folds.
- **Discretionary exits.** The manager gave back R1,386 in the frozen era and 98 of 103 points on 09-14. Keep it off; brackets plus a time exit are testable, a rule-soup is not.
- **Iterating the live config daily.** Five regimes in eight days; n = 0 on the current one.

---

## 4. Sizing and instrument selection

Yes, three US index CFDs are one bet with three tickets. Typical 1h return correlation among US30/US500/USTEC is 0.85–0.95, and the record shows it: 09-11 03:48:26–03:48:48 all three shorted within 22 seconds, all three closed 04:34:08–04:34:12 within four seconds, −R134.68 (1.4%) in one event. 09-08 10:19 US30m and US500m stopped in the same minute on a 93-pt Dow spike.

Worse, the min-lot floor sets risk, not the risk setting. At current stop geometry, `risk_per_trade_pct: 1.0` is unattainable on any of them:

| Instrument | Lots | Stop (pts) | Risk ZAR | % of R8,917 | Notional | Leverage |
|---|---|---|---|---|---|---|
| US500m | 0.14 | 52 | 116 | 1.31% | R17k | 1.9× |
| USTECm | 0.05 | 192 | 154 | 1.72% | R23k | 2.6× |
| US30m | 0.05 | 212 | 170 | 1.90% | R42k | 4.7× |
| US30m (frozen era) | 0.50 | 27 | 216–290 | 2.2–2.9% | R419k | 42× |

Basis: all three pay $1/pt/lot ≈ R16 (0.14 lots × 2 pts = R4.48; 0.5 lots × 18 pts = R144; both check). The `critic_max_risk_pct: 2.0` waves all of these through. `max_daily_loss: 90` is smaller than any single stop, so the day ends after one loss — correct behaviour, arrived at by accident.

The system's "minimum size" labels attach to 0.14 and 0.05. Most brokers allow 0.01 on these symbols. If yours does, the constraint is a constant in your sizing code, not the broker, and the fix is to derive lots from `risk_per_trade_pct` and the stop. If the broker floor really is 0.14, then a 12h-horizon system on this account cannot be run at 1% risk on more than one instrument, and the config should say 1.3% honestly.

US500m-only is the right call: lowest spread-to-range, smallest min-lot risk, and one position is all the diversification this account can afford — which is none.

---

## 5. Abandon or rethink, not tune

Five things in the record are structural:

1. **Wrong horizon for the effect.** Five days of hourly bars predicting the next twelve hours on US indices is a lookback/horizon pair where trend-continuation is at best absent and plausibly reversed; documented index momentum lives at 1–12 month lookbacks. The permutation test can't distinguish "no information" from "information with the wrong sign at this horizon," but real < null-mean and the 09-11 tape both point the same way. No weight vector or threshold fixes a hypothesis pointed at the wrong timescale.
2. **The score is uncalibrated.** "−0.71" carries no probability. A rebuild should emit an expected forward return (or calibrated probability) and trade only when |E[r]| exceeds cost. A score that saturates on a 0.056% EMA gap can't be made to mean anything by thresholding it.
3. **The backtester's baseline is +25%.** Until you know why (drift capture via long bias, or same-bar TP-first resolution), no number it produces can be read against zero.
4. **136/136 shorts in ten days with a symmetric analyzer.** Not a sign bug — it's a 1–2 day EMA indicator sampled every fifteen minutes. But it means the live record measures the week's direction, exactly as your own `one_way_book` veto said, and it never once tested the long side. Your synthetic test fed pure trends; feed it a sideways sine wave and see what it emits.
5. **Config sprawl caused defects.** Two exit geometries (pct and points), three thresholds (0.35 / 0.45 / 0.65), two daily-loss caps (3% and R90), a lot multiplier, a dead daily-target subsystem. Defect #2 (inverted geometry) and the 0.5-lot book are both config accidents. A rebuild should have fewer than ten tunable fields.

---

## 6. Config, corner by corner

### risk_settings

| Field | Now | Action | Why |
|---|---|---|---|
| `kill_switch` | false | **true** | §1. The only positive-EV change. |
| `pilot_enabled` | true | **false** | Same. Redundant with kill_switch; keep one master switch. |
| `pilot_min_score` | 0.65 | Cannot matter | Noise clears it 44% of the time. If trading anyway, 0.90 to cut frequency; it still won't filter. |
| `sentiment_threshold` | 0.45 | **Delete** | Not referenced by any trade reason. Third threshold on the same score. Dead or contradictory. |
| `risk_per_trade_pct` | 1.0 | Keep the target; **fix the sizer** | Actual risk at min lot is 1.31–1.90%. Either lots derive from this or the field is decorative. |
| `critic_max_risk_pct` | 2.0 | **1.0** (= risk_per_trade_pct) | This is the leak that let 1% become 1.9%. At 1.0 the min-lot problem surfaces as a block instead of a loss. |
| `max_daily_loss` | 90 | Keep, set **120** (one full stop) | Currently below one stop, so "one loss and done" by accident. Make it by design. |
| `max_daily_loss_pct` | 3 | **Delete** | Duplicate of the above with a different value (R267). Two caps, one purpose. |
| `max_open_positions` | 1 | Keep; **verify global enforcement** | 09-11 shows three concurrent positions. |
| `max_trades_per_day` | 3 | **1** | 09-14 hit the cap with three USTECm trades in nine hours on a "12-hour" horizon. |
| `instruments` | [US500m] | Keep | §4. Do not re-add the others. |
| `trading_window_*` | 07:00–21:00 UTC | Cannot matter | Governs entries only; a 20:59 entry runs to 08:59. 13 of 46 live-brain trades were entered outside it, so it wasn't enforced before 09-14. Leave. |
| `session_only` | false | **Delete** | A window *is* session-only. Duplicate concept. |
| `default_sl_pct` / `default_tp_pct` | 0.75 / 1.5 | **Delete** | Overridden by `point_exits` for the only live instrument, and they disagree with it (1.5% vs 1.02%). Two geometries is how defect #2 happened. |
| `point_exits.US500m` | sl 52 / tp 78 | Keep if trading | 1.5:1, stop at 1.47× the 35.3-pt routine 12h travel. Expectancy-neutral on noise; not the problem. |
| `lot_multiplier` | 8 | **1, then delete** | §3. A multiplier on a min-lot account. |
| `run_start` / `run_end` | null | Delete or use | Dead. |
| `guard_mode` | "learn" | Document or delete | Opaque; blocks were honoured regardless. Whatever it means, use the strictest mode. |
| `daily_target`, `daily_target_stretch`, `target_giveback_pct`, `target_loss_pct`, `day_banked_on`, `day_soft_on` | 0/0/20/50/null/null | **Delete the subsystem** | Disabled and dead. A daily target is path-dependent sizing; it cannot add expectancy. |
| `cooldown_until` | null | Keep | State. |
| `max_drawdown_pct` | 10 | Keep; **fix `equity_peak`** | Against the true peak (10,710.07) the account is −16.7% and this rule has already fired. |
| `equity_peak` | 9,590.17 | Set to true peak or document the reset | See above. |
| `critic_enabled` | true | Keep | The critic's `stop_inside_noise` block was the single most correct action in the record. |
| `critic_min_stop_atr` | 1.25 | Keep | Fine. |
| `manager_exits` | false | Keep off | §1e. R1,386 given back in the frozen era; 98 of 103 pts on 09-14. |
| `scout_enabled` / `probation_enabled` | false / false | Keep off; delete the paths | §3. |

Also: promote the critic's `expectancy_drift` ("last 30 average −10.59, 10W/20L — the edge is negative right now") and `one_way_book` (40/40 short) from warn to **block**. Both were right; both were ignored.

### brain_settings

| Field | Now | Action | Why |
|---|---|---|---|
| `min_opinion` | 0.35 | **Delete** | Second threshold below pilot_min_score; below the noise median. Everything clears it. |
| `horizon_minutes` | 720 | Keep for shadow-logging only | The only horizon the sweep "found", and the validation says it's noise. Confirm the validator's `12` is bars. |
| `cooldown_minutes` | 720 | Keep = horizon | Was not in force before 09-14 (10–15 min re-entries). |
| `w_trend`, `w_rsi`, `w_momentum`, `w_structure` | 0.25 each | Cannot matter | Four transforms of one 5-day price path; any convex combination is the same information. These are not the sweep's winner, so the sweep's number never applied to the live system anyway. If trading, set `w_structure` 0 — it's the component that turns "at the bottom of the range" into a short. |
| `self_tune` / `learn_weights` | false / false | Keep off | Learning on a target that noise clears 44% of the time fits noise. |
| `analysis_timeframe` | 1h | Cannot matter as is | 1h × 120 = 5 days for a 12h bet. §5(1). |

---

## 7. If you rebuild

I don't have evidence for any specific signal in this pack and I won't pretend to. What I can specify is the process, the gate, and the honest odds.

**Hypothesis first, sweep never.** Pick one documented, retail-accessible effect on one instrument and write down before testing why it should exist and at what horizon. The candidates with literature behind them on US indices are low-frequency: return concentration by time of day (the overnight/session split), time-series momentum at 1–12 month lookbacks with weeks-long holds, and exposure conditioned on realised-volatility regime. All are mostly about *when to be long*, not when to short the Dow at 07:43 UTC. All have a cost problem at this account size (a 0.14-lot US500m position is 1.9× leverage; multi-day holds pay swap).

**Data.** Five or more years of 1h or daily bars for one instrument, from the broker so spreads and swaps are real.

**Gate — all of it must pass before an order is placed:**

1. Conditional forward-return table: signal quintiles → mean forward return at the chosen horizon, monotone, extremes differing by more than 2× round-trip cost.
2. Demeaned block-bootstrap permutation (24-bar blocks, 500 sims): real above the null's 95th percentile.
3. Rolling walk-forward, ≥ 8 folds: ≥ 6 positive, mean > 2 SE.
4. Costs at 2× quoted spread plus swap for the holding period plus 1 pt slippage.
5. Both sides profitable over the sample, or the signal is declared long-only and tested as such.
6. ≤ 20 configurations examined in total, every one logged including failures.
7. Then 60 trading days shadow with orders disabled, ≥ 100 signals, realised forward return per signal within 1 SE of the backtest.
8. Then min lot, one position, R120 daily cap, 10% drawdown kill from a correctly maintained peak.

**Time and money.** Research 4–8 weeks of evenings; shadow three months; first real lot around month five at the earliest. Rand at risk during research and shadow: zero. If it works, a sound system at 1–2 trades a month and 1% risk makes perhaps 10–20% a year — **R900–1,800 on this account**. That is the size of the prize. The honest framing is that the account is tuition and infrastructure, not income, and the base rate for a solo retail engineer finding a post-cost edge in index CFDs at intraday horizons is low.

**What is available quickly:** stopping the bleed (today, R0); the component-level diagnostic in §2 change 3 (one evening, on data you already hold); a config shell without contradictions (one evening). Profitability is not available quickly, and anyone who tells you it is has not run the shuffle.

---

## What would change my mind

A fixed-720m-window study on ≥ 300 non-overlapping signals spanning at least one rising and one falling month, showing (a) median forward MFE ≥ 1.0R for |score| ≥ 0.65 entries versus ≤ 0.6R for shuffled-timing entries, (b) sign(score) predicting sign of forward return with a margin above 2× cost, and (c) the same config beating a demeaned block-bootstrap null at p < 0.05 with 6/8 positive rolling folds. If that arrives, I'll say so. Nothing in the 140 live trades, the 1,467 backtest trades, the 120 shuffles, or the 8 folds comes within sight of it.