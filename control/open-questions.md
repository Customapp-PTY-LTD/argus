# Open questions

Blockers and shaping questions for upcoming stages. When one is settled, move the outcome to the [decision log](decision-log.md).

## Blocking Stage 1

- ~~**Which trading platform/API?**~~ **Settled 2026-08-06 (after an OANDA detour, see decision log):** MT5 demo (MetaQuotes-Demo) via MetaApi with a small paid top-up. Currently blocked on: topping up the MetaApi account so deployment unlocks. Account currency is USD on this instant demo - ZAR is a go-live-era question.
- ~~**Where does the backend run?**~~ **Settled 2026-08-06:** MetaApi cloud bridge - no self-hosted terminal (see [decision log](decision-log.md)). Remaining sub-question, not blocking Stage 1: which managed worker host (Railway/Fly/Render) when the bot needs to be always-on at Stage 4/5.

## Blocking Stage 2

- **Which news source(s)?** Compare cost, latency, and coverage. Candidates to evaluate: financial news APIs vs RSS feeds.
- **Sentiment scoring approach:** LLM-based scoring vs a dedicated sentiment model - cost per headline at the expected volume matters.

## Shaping (not yet blocking)

- **Go-live broker (mandatory change at Stage 7):** OANDA does not accept South African residents for live accounts, so the practice-phase broker cannot be the live one. Requirements when the time comes: accepts SA residents, FSCA-regulated, ZAR-denominated account, and an API (or MT5 + bridge - re-opens the MetaApi/VPS question with real-money security posture). Candidates to evaluate then: IG South Africa, Khwezi Trade, HFM, Exness.

- ~~**Which instruments first?**~~ **Settled 2026-08-06:** US indices - S&P 500 (`US500`), Nasdaq 100 (`USTEC`), Dow (`US30`) - all confirmed tradeable on the demo account. Shapes Stage 2: news sources should cover US markets/macro, and index CFDs trade nearly 24/5 with a news-rich calendar.
- **WhatsApp channel:** reuse existing WhatsApp Business API infrastructure or a separate number for the bot?
- ~~**Bot ↔ portal data contract**~~ **Settled 2026-08-06:** shared Supabase DB (see [decision log](decision-log.md)) - bot writes with the service role, portal reads with anon, risk settings flow portal → DB → bot.
