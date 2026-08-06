# Status

**Current stage:** Stage 1 PASSED (2026-08-06) - Stage 2 (news/sentiment pipeline) is next
**Mode:** Demo only - no real money anywhere in this project yet
**Last updated:** 2026-08-06

## Now

- **Database live:** Supabase project "Argus" with schema v1 applied (`supabase/migrations/`) - status, risk settings, signals, decisions, trades, backtests, account snapshots. RLS on.
- **Bot heartbeat running:** `cd src && python3 -m argus` lights the watchfire - writes `bot_status` every 15s, honors the portal kill switch within one beat, stands down to standby on Ctrl-C. Needs `config/settings.toml` (gitignored; copy from the example).
- **Portal live:** `admin-portal/` reads the DB with the anon key - bot state, risk settings (round-trips to the DB), and honest empty states for trades/signals/backtests until real data flows. Account tiles show "awaiting MT5 connection" until Stage 1 delivers snapshots.
- Verified end to end: bot running → beacon lit in portal; kill switch → paused within one heartbeat; SIGTERM → standby; dead process → "stale - no heartbeat".
- **Stage 1 gate PASSED (2026-08-06):** live prices + test trade opened/closed on demo `5054026237@MetaQuotes-Demo` through the MetaApi bridge (topped up ~$7). Portal tiles show the live $100k paper balance; broker chip green. See [stage-gates.md](stage-gates.md).
- MetaApi credit burns per deployed account (~$10-15/mo) - watch the balance; exhaustion undeploys the account (probe fails Forbidden → top up, rerun).

- **Broker demo swap DONE (2026-08-06):** Exness demo `414117435@Exness-MT5Trial6` live through MetaApi; MetaQuotes account undeployed. Index trades work: first Dow trade (`US30m`) executed and closed via `python -m argus trade ...`.

## Next action

Open the Stage 2 entry gate: choose news source(s) covering US markets/macro - compare cost, latency, coverage in the decision log - then build the standalone sentiment pipeline (headlines → scores → `signals` table, zero trading code). The portal's Signals page is already wired to display them.

## Stage progress

| Stage | State |
|---|---|
| 1. MT5 demo connection | not started |
| 2. News/sentiment pipeline | not started |
| 3. Backtesting | not started |
| 4. Decision engine + paper trading | not started |
| 5. WhatsApp control layer | not started |
| 6. Offline retraining loop | not started |
| 7. Go-live decision point | out of scope |
