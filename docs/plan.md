# MT5 AI News-Trading Bot - Project Plan

Controlled via WhatsApp. Starts on a **demo (paper money) MT5 account only.**

---

## Goal

A bot that:
1. Reads news/sentiment in near real-time
2. Combines it with price data to make buy/sell/hold decisions
3. Executes trades on an MT5 **demo account**
4. Logs every decision + outcome for review
5. Is controlled/monitored via WhatsApp
6. Improves over time via **offline retraining on logged data**, not live in-the-moment learning

---

## Guiding principles

- No real money until the strategy has proven statistical edge on paper.
- Every trade decision must be logged with the reasoning behind it (news scored, indicators used).
- "Learning" happens in batches, offline, on accumulated trade history - not live reinforcement learning on real trades.
- Small, working pieces first. Prove each stage before stacking the next.

---

## Architecture

```
News Sources (APIs/RSS) -> Sentiment Scoring -> Decision Engine -> MT5 (demo) -> Trade Log (DB)
                                                      ^                              |
                                              Price/Indicator Data                   |
                                                                                     v
                                            WhatsApp Business API <-> Backend Service
```

**Components:**
- **Backend service** (Python) - orchestrates everything
- **MT5 connection** - `MetaTrader5` Python package, demo account
- **News/sentiment pipeline** - news API/RSS -> LLM or sentiment model -> score
- **Decision engine** - combines sentiment + technicals -> signal
- **Database** - SQLite to start - logs every trade, decision, and outcome
- **WhatsApp Business API** - webhook for commands + notifications

---

## Build order

### Stage 1 - MT5 demo connection
- Open MT5 demo account with a broker
- Connect via Python `MetaTrader5` package
- Script: pull live price data, place a manual test trade, close it
- **Goal:** confirm the pipe works end to end

### Stage 2 - News/sentiment pipeline (standalone)
- Pick news source(s): financial news API, RSS feeds, or similar
- Run headlines/articles through sentiment scoring (LLM-based or a sentiment model)
- Log scores to the database - **no trading yet**
- **Goal:** build a history of sentiment signals to evaluate later

### Stage 3 - Backtesting
- Pull historical price data for target instruments
- Test: did past sentiment signals actually predict price moves?
- **Goal:** find out if there's a real edge before wiring up any trading logic
- Be honest here - if there's no edge, adjust the signal or the approach before moving on

### Stage 4 - Decision engine + paper trading
- Combine sentiment + technical indicators into buy/sell/hold logic
- Add risk management: position sizing, stop loss, take profit, max daily loss
- Wire decisions into MT5 demo account execution
- Log every trade with the reasoning behind it

### Stage 5 - WhatsApp control layer
- Set up WhatsApp Business API webhook
- Commands to support:
  - `status` - current positions, P&L
  - `pause` / `resume`
  - `explain <trade>` - reasoning behind a specific trade
  - `set risk <%>`
  - `report` - performance summary (day/week)
- Outbound notifications: trade opened/closed, daily summary, unusual news flagged

### Stage 6 - Offline retraining loop
- Periodically review logged trades: which signals worked, which didn't
- Retrain/tune the decision engine on accumulated data
- Re-backtest before deploying any updated logic
- Still demo-only at this stage

### Stage 7 - Only after sustained, honest demo performance
- Revisit whether to go live, with tiny position sizes
- Not part of this build plan yet - a separate decision point

---

## Tech stack

- **Language:** Python (backend/logic), MQL5 optional if moving EA logic into MT5 natively later
- **MT5 integration:** `MetaTrader5` pip package
- **Database:** SQLite (upgrade later if needed)
- **Scheduling:** APScheduler or a simple polling loop
- **WhatsApp:** WhatsApp Business API webhook (Node/Python receiver)
- **News/sentiment:** news API + LLM-based scoring

---

## Open questions to settle before Stage 1

- Which broker for the MT5 demo account?
- Which instruments to focus on first (forex pairs? indices?)
- Which news source(s) - cost, latency, coverage tradeoffs
- Where will the backend run (local Mac, VPS, cloud)? MT5 terminal itself needs to stay running for the Python package to connect to it.

---

## Reminder

This plan intentionally puts backtesting *before* any live-feeling execution, and paper trading *before* real trading. Skipping stages to get to "it's trading!" faster is the most common way these projects lose money or produce false confidence in a broken signal.
