# The knowledge base — book canon, encoded as testable rules

How book knowledge enters argus: a teaching becomes a **hypothesis** (a rule
or evidence component in code), the sweep replays it against years of real
market, and only out-of-sample survivors get adopted. No wisdom is trusted
on authority — not even the classics. Sources are the public trading canon
(Murphy, Elder, Wyckoff, Van Tharp, Douglas), distilled, never copied.

## Implemented — already earning grades

| Teaching | Source tradition | Where it lives |
|---|---|---|
| Trend is measured by moving-average relationships | Murphy, Dow theory | EMA20/50 spread (`analysis.py`) |
| Momentum confirms or denies trend | Murphy | 30-bar rate of change |
| Overbought/oversold pressure | Wilder (RSI) | RSI14 evidence |
| Support/resistance; breakouts resolve ranges | Fidelity chart patterns, Wyckoff | structure evidence (2h range) |
| Let winners run, cut losers on time | trend-following canon | horizon reviews + conviction extensions |
| Never trade without a stop | Van Tharp risk math | broker-side SL/TP, always |
| Scheduled news whipsaw is untradeable | event-driven canon | calendar stand-aside guard |
| Win rate is not profitability; expectancy rules | Van Tharp R-multiples | Edge tile (payoff ratio) |
| Never let a winner become a loser | trend-following canon | breakeven lock + profit-protect exit (2026-08-11) |
| A dead thesis doesn't earn the full stop | Douglas, Elder | flip cut: losing + conviction flipped → smaller loss now |
| The market teaches which setups are yours | Douglas (discipline) | the playbook |
| Psychology is the weakest link — automate it | Douglas | argus itself |

## Candidates — queued for the next sweep to validate

| Hypothesis | Source tradition | Encoding plan |
|---|---|---|
| Higher-timeframe trend vetoes lower-timeframe entries | Elder's Triple Screen | 1h EMA trend must agree, else halve conviction |
| Volatility-scaled stops beat fixed % | Wilder (ATR), Van Tharp | SL/TP = k × ATR(14) instead of fixed pct |
| Double tops/bottoms mark reversals | Murphy ch. 5 | swing-point detector on 15m bars |
| Volume confirms breakouts | Wyckoff, Murphy | tick_volume ratio vs 20-bar average on breakout bars |
| RSI divergence precedes turns | Wilder, Murphy | price high vs RSI high comparison at swing points |
| ~~Buy dips in uptrends (trend-filtered RSI pullback)~~ **implemented 2026-08-13** | Elder | Strategy 2: `pullback_score` in analysis.py, modeled in the sim |
| Time-of-day edge (open drive, lunch chop, close push) | session-structure canon | hour-of-day gate learned per setup |
| Risk a fixed fraction of equity, not fixed lots | Van Tharp position sizing | size from equity × risk% ÷ stop distance |

**Rule of entry:** a candidate ships only inside the sweep first. If it
survives walk-forward across the archive, it earns a weight or a gate in
the live bot, logged in the decision log like every other adoption.
