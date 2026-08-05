# Decision log

Every meaningful decision, newest first. Format: date, decision, reasoning, alternatives considered. Backtest results (good or bad) get logged here too - honesty is the point.

---

## 2026-08-05 - Project named "argus", private repo

- **Decision:** Codename `argus`; private GitHub repo under `aidankeown`.
- **Why:** The hundred-eyed watchman fits a bot that never stops scanning headlines. Private because the repo will reference broker/API configuration.
- **Alternatives considered:** alphapilot, kestrel, blackbird, tradepilot, mt5-news-trader.

## 2026-08-05 - Demo-only, gated build order adopted

- **Decision:** Follow the staged plan in [../docs/plan.md](../docs/plan.md): backtesting before any trading logic, paper trading before any go-live discussion, offline batch retraining only.
- **Why:** Skipping stages is the most common way news-trading projects lose money or build false confidence in a broken signal.
