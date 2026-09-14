# Verdict

No edge has been demonstrated, and this record cannot demonstrate one — not mainly because it is small, but because none of the 138 trades ran the configuration your own sweep supports. Split by what was actually executing:

| Era | Trades | Signal | Exit actually enforced | Closed P&L |
|---|---|---|---|---|
| A: frozen brain, Sep 7–9 | 94 (45 US30m @0.50 lot, 49 US500m @0.14) | constant (−0.71 / −0.52) | median hold ~6 min; sl:tp inverted 27:18 | **−R605** |
| B: live brain, Sep 10–11 | 41 | −0.42 to −1.00, 100% short | manager at ~60 min | **−R320** |
| C: live brain, 720 min, Sep 13–14 | 1 closed, 2 open | short | manager closed the one closed trade at 3.4 h | +R5, −R25 floating |

Era A measures a constant. Era B measures a 60-minute configuration the sweep already rejected, and the MFE data says so unambiguously: losers never went favourable (mean MFE 0.12R), 0 of 41 reached target, 1 of 41 reached 1R. Era C is one trade. The 720m hypothesis has not started being tested.

What the record shows hard (three overlapping attributions of the −R920 closed loss):

1. **Size, not signal.** −R547 of −R920 is fossil-era US30m at 0.5 lots — 10× the size used later, 32× the ZAR risk of the simultaneous US500m trade (R216 vs R6.73 per trade). 
2. **Trades the system said not to take.** 15 of 41 Era B trades were "scout: below the money bar" or "probation: banned setup": 3W/12L, −R150.
3. **One view, fired 17 times.** Sep 11 03:48–09:00: three correlated instruments, 17 shorts, 1W/16L, −R502, equity −5.4% in five hours.

And one decision-changing number: even if the sweep's 720m edge is real, it is ~0.024 per trade (32.3 over 1,374) — about 1.8 S&P points, **≈R4 per trade at 0.14 lots**. Your `daily_target` is R1,000, 11% of equity. The gap between those two numbers is what produced 65 trades a day at 0.5 lots.

So: this cannot be made profitable by tuning. It can be *tested* — one config, one instrument, ~60 trades, 2–3 months — and the likely outcomes are (a) a real edge worth single-digit rand per trade at this account size, or (b) nothing. Below: the evidence, the test, and what would change my mind.

---

## 1. Is there an edge? Entries vs exits, by era

### Era B — entries fail at 60 minutes; exits are not the problem

41 closed, all short, geometry ≈1.47:1 (US30m ~95:140 pts, US500m 15:22, USTECm ~94:141), median hold 1.0 h.

- **MFE** median 0.20R, mean 0.28R. Reached 1R: 1/41 (B14, 1.22R). Reached the ~1.47R target: **0/41**.
- **MAE** median −0.34R, mean −0.39R. Adverse beat favourable *inside the first hour*.
- **Losers (26):** mean MFE **0.12R**. Wrong from the first bar. "The move never came."
- **Winners (15):** mean MFE 0.54R, realized +0.38R → exits harvested ~70% of what existed.
- Realized: WR 37%, avg win +0.38R, avg loss −0.40R → **−0.12R per trade**. Configured payoff 1.47 (breakeven WR 40%); realized 0.95 (breakeven 51%).

No exit rule rescues a distribution whose losers carry 0.12R of MFE. This agrees with the sweep (no intraday edge) and with the known weak mean-reversion of index returns at 30–60 min, so it will survive a larger sample.

Score vs outcome, weakly in the sweep's direction: |score| ≥0.80 → 7W/6L (+R37); 0.65–0.79 → 5W/8L (−R206); <0.65 (all scouts/probation) → 3W/12L (−R150). n≈13 per bucket: a hint, not a result.

The `one_way_book` veto is right. Non-scout trades: Sep 10 (Dow −0.7%) 10W/2L, +R191; Sep 11 (Dow +0.4% by 09:00) 2W/12L, −R360. Same signal, same direction, opposite market. **The P&L is the market's drift, not the signal.** Correlation with the trend, not evidence of skill either way.

### Era A — a clean measurement of the exit machinery

The signal was constant, so only exits vary: this is the one thing the fossil era is good for. US30m, 45 trades, configured 18-pt target / 27-pt stop:

- 28W/17L = 62%. Breakeven for 18:27 is 60% — *as configured* it was marginally positive.
- Realized: avg win R94 = **11.8 pts**; avg loss R188 = **23.5 pts**. Payoff 0.50 → breakeven 67%. Lost.
- Cause: a profit-lock exit at exactly +10.6 pts (0.39R) fired on at least six winners (#35, #37, #52, #54, #78, #91) — #52 had MFE 51 pts (1.89R), #35 had 27 pts (1.0R) — while losers ran to the full 27-pt stop. **Profits at 0.4R, losses at 1.0R.**
- The same manager is still the exit in Era B (39/41 exits; 0 TP, 2 SL), and B15/B16/B42 show the giveback rule surrendering 86–93% of MFE to exit at scratch.

Real, measured, second-order. At 60 minutes there was nothing for it to harvest.

### The 720m thesis — untested, and this week would have hurt it

I reconstructed approximate 12-hour outcomes for the Era B US30m signals from the entry prices of later trades (sparse, but usable). The Sep 11 shorts — 00:09 @52178, 03:48 @52171, 04:49 @52245, 05:49 @52301, 06:52 @52334, 08:07 @52283 — face a market at ~52,400 by 09:00 and 52,446 by Sunday night.

- At the 95-pt stop: six of eight signals from Sep 10 14:02 onward are certain full stop-outs, a seventh probable — ≈**−7R ≈ −R530**, versus the −R97 those ten non-scout US30m trades actually cost at 60 min.
- At a 720m-sized stop (~450 pts, none hit): they time out at −0.15R to −0.6R each; with Sep 10's wins the ten sum to roughly **−2R, ~30% WR**.

That's ~2 independent episodes, not a refutation of 63%. But go in expecting weeks like this, and notice: **the fix for Sep 11 is not the horizon.** It is not re-betting a falsified view six times in six hours.

### Caveat on the MFE tool

Several trades record MFE below their own realized favourable exit (#16: exit +18 pts at TP, MFE 1.0 pt; #70: 18 vs 7; #41/#48/#83: ~17 vs 12–13), and bar counts far below minutes held (B18: 1.58 h, 2 bars; B22–24: 2.8 h, 34–36 bars; #10: 18 h, 5 bars). Coverage is patchy and/or the candle feed isn't the fill feed. MFE and MAE are both understated, so the Era B comparison stands, but "12% reach 1R" is a floor. Add a bars/minutes coverage ratio per trade and set MFE := max(MFE, realized). Also #11: a 6-pt adverse wick against a 3-pt broker stop that never fired — either the stop wasn't resting server-side or the candles aren't your prices. Find out which.

---

## 2. The three changes, with numbers

### #1 — Make the live exit the backtested exit

`horizon_minutes 720` has been set since Sep 11 12:20 and has governed zero completed trades; B42 was closed by the giveback rule at 3.4 h (MFE 89 pts → exit +6). Until the exit *is* the horizon you are not testing the sweep.

**Set:** manager time-decay **OFF**, giveback/profit-lock **OFF** for the test; **US500m sl 52 pts** (1.5× the 35.3-pt 720m range your critic measured — binds on ~5–10% of trades, not the ~35–40% that 26 pts would); **tp none**, or 78 to keep 1.5:1 knowing it will rarely bind; **critic_min_stop_atr 1.25**; **lots 0.11** → R ≈ 52 × 0.11 × R16/pt ≈ **R92 = 1.0%**.

**Expect:** 85–90% of trades exit at 12 h, so realized P&L per trade becomes the 12h drift conditional on the signal — the exact quantity the sweep scored at 60–63%. If the sweep is right: WR near 60%, outcomes mostly ±0.1–0.5R, R3–8 per trade. If you see 50%: the sweep was an artifact.

### #2 — Collapse the book to one bet

**Set:** `instruments = [US500m]`, `max_open_positions = 1`, `cooldown_minutes = 720`.

**Why:** your three instruments open on the same score within 10–20 s (00:05:15 / 00:05:27; 03:48:26 / :38 / :48) and move together — Sep 10 00:05→14:02: −0.70%, −0.75%, −1.07%; Sep 11 03:48→08:39: +0.38%, +0.35%, +0.80%. Per-signal-event risk today is R169 + R154 + R58 = **R381 = 4.3%**; the R500 daily cap covers 1.3 events. Then the 60-min cooldown re-fires the same view hourly.

**Expect:** Sep 11 becomes one or two trades at −0.5 to −1R (−R45 to −R90) instead of −R502; the cap covers five stop-outs instead of one; each trade is an independent observation instead of a triple count.

### #3 — Freeze the hypothesis: threshold up, scouts off, learners off

**Set:** `pilot_min_score 0.65` (the sweep's best cluster; live buckets agree directionally); scout mode **off**; probation mode **off**; `self_tune false`, `learn_weights false`.

**Why:** scouts/probation were 15 of 41 trades, 3W/12L, −R150 — half the era's loss on trades the system said not to take. The learners are training on a 100%-short, one-regime, 40-trade book; whatever they learn is Sep 7–11's trend. B43, open now, is a probation trade at score −0.48 carrying R170 (1.9%) — its outcome is uninformative either way.

Free replacement: you already have the excursion reconstructor. Log every sub-threshold signal and score its hypothetical 720m outcome from candles. That is what "learning volume" should cost.

Also calibrate the threshold against noise: your own test returned **+0.52 on a random walk**, which clears `pilot_min_score 0.5`. Run 1,000 random walks through the analyzer; if P(|score| > 0.65) exceeds ~10%, the threshold sits inside the null distribution and #3 is not enough.

---

## 3. Stop doing

- Firing scout and probation trades with real fills.
- Re-firing the same direction every 60 min after a loss (cooldown → 720, or block same-direction re-entry until the score has crossed zero).
- Letting the manager exit at 60 min or on giveback during a 720m test. It was never backtested and it is 39/41 of your exits.
- Trading US30m and USTECm on this account (§4).
- Running `self_tune`/`learn_weights` on a one-way book.
- Letting the pilot open trades the day-guard closes 60 s later (#76/#77 Sep 8 14:52; #93/#94 Sep 9 11:11; B40/B41 Sep 11 08:39). Pilot must read guard state first.
- Chasing `daily_target 1000` / `stretch 500` — 11–17% of equity per day against an edge your sweep scores at ~0.02% of notional per trade. It is coupled to firing behaviour; delete it or set it to something the edge can reach.
- Re-tuning stop/target points from this record (0 TP, 2 SL in 41 — they didn't bind) or weights (§5).
- Reading `hold_hours` as a cause. #10/#11 reached 4.0R and 2.6R *because* they survived an accidental overnight without touching stop or target; the −0.5R exits at 1.0 h crystallized losses the path had already produced. Hold time is where the path ended, not why.

---

## 4. Sizing and instruments

Actual risk per trade (all three ≈ R16/pt/lot):

| | Era A | Era B | Now (`point_exits`) | Lot for 1% (R90) |
|---|---|---|---|---|
| US30m | 27 pts × 0.50 = **R216 (2.2%)** | 95 × 0.05 = R76 | 211 × 0.05 = **R169 (1.9%)** | 0.03 |
| USTECm | — | 94 × 0.05 = R76 | 193 × 0.05 = **R154 (1.7%)** | 0.03 |
| US500m | 3 pts × 0.14 = **R6.7 (0.07%)** | 15 × 0.14 = R34 | 26 × 0.14 = R58 | 0.11 at 52-pt stop |

Era A's US30m carried 32× the ZAR risk of the simultaneous US500m trade, on a constant signal; that one cell is −R547 of −R920. The two −5% half-days — Sep 8 14:28–15:03 (#72–#77, −R619 in 35 min) and Sep 11 03:48–09:00 (−R502) — are the same mechanism: one view, re-fired, at 2–4% per event.

Three US indices is one bet with a hidden Nasdaq beta (~1.5× US500m on this week's moves). If the 0.05 floor on US30m/USTECm is real, a 720m-sized stop puts each at 1.7–1.9% per trade and the trio at 4.3% per view; the account cannot run the test at 1% on those two. US500m can (0.01-lot steps; 0.11 lots at 52 pts = 1.0%). And since Sep 13 the critic has been *blocking* US500m on stop width while passing the other two — so the live system is currently trading exactly the two instruments it shouldn't.

One instrument, one position, 1% per 12-hour view. Add a second only if it is not a US equity index.

---

## 5. Re-think, not tune

Three things in the record say specific parts need re-thinking. None says the project is worthless.

**(a) The four inputs are one input.** Every reason string in 138 trades has all four components agreeing. The sweep's top-10 return 26–32 across weight vectors as different as [0.35, 0.35, 0.22, 0.09] and [0.34, 0.06, 0.25, 0.34]. Weight-insensitivity plus unanimous components is collinearity: the composite is a single momentum score wearing a "confluence" narrative. So the |score| threshold is a momentum-strength threshold, the self-tuner is fitting noise on a rank-1 signal, and the 4-way framing overstates confidence. A real second input must be able to *disagree* with momentum — a vol regime, time-of-day, or a mean-reversion term with the opposite sign at RSI < 30. Note the lookbacks too: EMA20/50 on 1h (1–2 days), RSI (14 h), ROC (30 min), structure (2 h). For a 12-hour bet, a 30-minute ROC and a 2-hour range are noise inputs — defect #3 in reverse. The sweep already demoted structure to 0.06–0.09.

**(b) "Sitting on support" is a long setup being used to short.** The Sep 11 signals were the strongest in the record (−0.83 to −0.85, RSI 19–29, price at the low of the 2h range after a −1% half-hour) and they sold the low into a bounce. The two "breakdown-below-support" trades (B14, B17 — price already through the floor) went 2/2, +R133, MFE 1.22R and 0.87R. n=2 proves nothing; the logic is still sound: continuation is a break of the range, not a touch of its edge. Paper-score the two `setup_key`s separately at 720m.

**(c) The sweep is weaker than it looks, and the edge is small even if real.** 6,831 configs, one 70/30 split, and every entry in the top-25 — including 5m/120m with n=61 — carries the label "out-of-sample edge." That label is a threshold, not a test that accounts for 6,831 draws. Check whether sweep trades overlap (one per bar while |score| > thr): if so, 1,374 / 3 instruments / 12-bar overlap ≈ 40 twelve-hour windows per instrument, and 63% on 40 has a 95% interval of roughly 48–78%. Re-run as a rolling walk-forward with non-overlapping trades before trusting 720m. And the magnitude is ~R4 per trade at 0.14 lots: at this account size the system is a research rig in every scenario, not an income source.

**What would change my mind.** Run §2's config — US500m, 720m, manager off, ≥0.65, one position, 1% — for 60 trades (at 0.5–1.5 signals/day, 2–3 months):

- WR ≥ 58% and mean R > +0.05 → the sweep is probably real. Extend to 200.
- WR 50–56% → an edge of a few rand per trade at any size this account can fund. Stop as a trading system; keep as research if you want.
- WR < 50% or mean R < 0 → selection artifact. Stop.
- Independently: if the random-walk null puts >10% of |score| above 0.65, or a non-overlapping rolling walk-forward loses the 720m result, stop before the 60 trades are done.

The fossil trades, the scouts, and everything at 60 minutes stay off the scorecard. The 138 trades you have are the cost of learning that the test hadn't started. Now it can.