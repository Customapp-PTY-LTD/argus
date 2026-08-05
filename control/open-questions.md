# Open questions

Blockers and shaping questions for upcoming stages. When one is settled, move the outcome to the [decision log](decision-log.md).

## Blocking Stage 1

- **Which broker for the MT5 demo account?**
- **Where does the backend run?** The MT5 terminal must stay running for the `MetaTrader5` Python package to connect to it. Note: the `MetaTrader5` pip package is **Windows-only** - on this Mac that means a Windows VPS, a Windows VM, or Wine. This likely decides the hosting question by itself and is worth settling first.

## Blocking Stage 2

- **Which news source(s)?** Compare cost, latency, and coverage. Candidates to evaluate: financial news APIs vs RSS feeds.
- **Sentiment scoring approach:** LLM-based scoring vs a dedicated sentiment model - cost per headline at the expected volume matters.

## Shaping (not yet blocking)

- **Which instruments first?** Forex pairs vs indices - affects news source choice and backtest data.
- **WhatsApp channel:** reuse existing WhatsApp Business API infrastructure or a separate number for the bot?
