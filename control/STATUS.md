# Status

**Current stage:** Stage 3 OPENED (2026-08-06) - replay harness built and first runs complete. Stage 2 in progress (news record accumulating). Stage 1 PASSED. Stage 4 partially live early via the logged paper-pilot gate override.
**Mode:** Demo only - no real money anywhere in this project yet
**Last updated:** 2026-08-06

## Now

- **Database live:** Supabase project "Argus" with schema v1 applied (`supabase/migrations/`) - status, risk settings, signals, decisions, trades, backtests, account snapshots. RLS on.
- **Bot heartbeat running:** `cd src && python3 -m argus` lights the watchfire - writes `bot_status` every 15s, honors the portal kill switch within one beat, stands down to standby on Ctrl-C. Needs `config/settings.toml` (gitignored; copy from the example).
- **Portal live:** `admin-portal/` reads the DB with the anon key - bot state, risk settings (round-trips to the DB), and honest empty states for trades/signals/backtests until real data flows. Account tiles show "awaiting MT5 connection" until Stage 1 delivers snapshots.
- Verified end to end: bot running → beacon lit in portal; kill switch → paused within one heartbeat; SIGTERM → standby; dead process → "stale - no heartbeat".
- **Stage 1 gate PASSED (2026-08-06):** live prices + test trade opened/closed on demo `5054026237@MetaQuotes-Demo` through the MetaApi bridge (topped up ~$7). Portal tiles show the live $100k paper balance; broker chip green. See [stage-gates.md](stage-gates.md).
- MetaApi credit burns per deployed account (~$10-15/mo) - watch the balance; exhaustion undeploys the account (probe fails Forbidden → top up, rerun). Since 2026-10-27 the runner emails ~10 min after the broker goes down and reconnects by itself after a top-up; set `[metaapi] credits_until` for an early warning (decision log 2026-10-27).
- **MetaApi key from the portal (2026-11-02, LIVE):** Settings > Broker connection takes a pasted key, tests it against MetaApi from the browser, and files it for the bot (insert-only table, never readable back). Code is on prod, the box and the portal; migration `20261102010000_metaapi_key_desk.sql` is applied and its 8 grant self-checks passed; the runner has published the account and token expiry (token expires 2026-11-04, source settings.toml until a portal key is applied). An unlimited key (no expiry) is accepted, so the 90-day renewal can end. The MetaApi account id is pasteable on the same panel (it was deleted and re-created on 2026-11-02, which a key alone cannot fix); the bot's broker account has to exist in MetaApi before it can connect. Not yet exercised: the Test button from a real browser and a first paste end to end. See the 2026-11-02 decision-log entry.
- **Size doubled, shown in rands per point (2026-10-28):** `lot_multiplier` 2 = 0.28 lots, about R4.62 per point (Exness's US500m minimum is 0.14 lots, about R2.31). The portal and daily email show rands per point, not lots (decision log 2026-10-28).
- **Runner freeze guard (2026-10-28):** the runner froze 18:00 UTC 2026-10-27 inside a broker call for 17h. Trade attempts now time out at 90s and a watchdog restarts a loop that stops finishing cycles (decision log 2026-10-28).
- **Reward:risk band 2x-5x (2026-10-28):** pilot targets are 2x-5x the stop by conviction (was a flat 1.5x); the critic's `rr_band` refuses anything outside it. Stops unchanged. Not backtested (decision log 2026-10-28).

- **Broker demo swap DONE (2026-08-06):** Exness demo `414117435@Exness-MT5Trial6` live through MetaApi; MetaQuotes account undeployed. Index trades work: first Dow trade (`US30m`) executed and closed via `python -m argus trade ...`.

- **Stage 2 pipeline live (2026-08-06):** `src/argus/news/` polls CNBC/Yahoo/MarketWatch RSS every ~3 min, lexicon-scores headlines, logs them to `signals` (kind='news', 60-min horizon); the same grader that marks chart opinions marks news calls. Zero trading on news - it earns a trigger via its accuracy record. `news_feed_connected` chip is finally lit.
- **Self-calibration live (2026-08-06):** argus adjusts its own trade threshold from its last 20 graded opinions (±0.05 steps, bounds 0.25–0.70, every move logged as a decision). Toggle on the Bot Brain page.
- **Learn mode complete (2026-08-06):** three learning loops running - confidence calibration (~30 min), evidence-weight learning (hourly, now over four indicators incl. the new **structure** reading: 2h support/resistance/breakouts), and **the playbook** - every bot trade fingerprinted by its setup, closed P&L banked against it, proven-loser setups refused. Bot Brain page shows the playbook.
- **Economic calendar live (2026-08-06):** ForexFactory weekly feed → `econ_events`; pilot stands aside ±10/5 min around high-impact US releases; dashboard lists upcoming movers. NFP trio lands 2026-08-07 12:30 UTC - first live test of the event guard.
- **Stage 3 replay harness live (2026-08-06):** `python -m argus backtest --days N` - backfills 1m candles, replays the live analyzer over history, grades every simulated opinion, re-weights evidence, picks the trade threshold from accuracy-by-conviction, seeds the playbook's separate bt_* columns. First verdict (this week's data): 5m horizon = NO EDGE (49% accuracy, -5.0%); horizon sweep found the edge at 60m (57% accuracy, 60% at conviction >=0.65, +3.71% sim net) → adopted: 60m horizon, 30m cooldown, 0.60 threshold. Run recorded in `backtests`.

## Next action

Let the news pipeline accumulate a graded record through a few sessions; then Stage 2 exit gate (headlines flowing on schedule, scores logged, zero trading — review accuracy) and open Stage 3: backtest harness over the collected candles + signals.

## Stage progress

| Stage | State |
|---|---|
| 1. MT5 demo connection | **PASSED 2026-08-06** |
| 2. News/sentiment pipeline | **in progress 2026-08-06** - RSS+lexicon v1 live, record accumulating |
| 3. Backtesting | not started |
| 4. Decision engine + paper trading | not started |
| 5. WhatsApp control layer | not started |
| 6. Offline retraining loop | not started |
| 7. Go-live decision point | out of scope |
