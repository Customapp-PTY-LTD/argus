# argus

AI news-trading bot for MT5, controlled via WhatsApp. Named for the hundred-eyed watchman - eyes on every headline, around the clock.

**Demo (paper money) account only.** Live trading is explicitly out of scope until the strategy proves a statistical edge on paper - see [docs/plan.md](docs/plan.md).

## How this repo is run

The `control/` directory is the control space for the project - read it before touching code:

| File | Purpose |
|---|---|
| [control/STATUS.md](control/STATUS.md) | Where the project is right now and the next action |
| [control/stage-gates.md](control/stage-gates.md) | The 7 build stages with entry/exit criteria - no stage starts until the previous gate passes |
| [control/decision-log.md](control/decision-log.md) | Every meaningful decision, dated, with reasoning |
| [control/open-questions.md](control/open-questions.md) | Unresolved questions blocking or shaping upcoming stages |

## Layout

```
docs/plan.md          The founding project plan
control/              Control space (status, gates, decisions, questions)
admin-portal/         Browser watch desk (appRouter + data-functions SPA,
                      live against the shared Supabase DB) - see admin-portal/README.md
supabase/             Schema migrations for the shared database
src/argus/            Python package - `cd src && python3 -m argus` runs the
                      heartbeat service (writes bot_status, honors kill switch)
  broker/             MT5 connection            (Stage 1)
  news/               News + sentiment pipeline (Stage 2)
  backtest/           Backtesting harness       (Stage 3)
  engine/             Decision engine + risk    (Stage 4)
  whatsapp/           WhatsApp control layer    (Stage 5)
  storage/            Supabase (Postgres) client - trade/decision log (all stages)
config/               Settings templates (secrets stay out of git)
scripts/              One-off and stage-proving scripts
```

## Ground rules

- No real money. Demo account only.
- Every trade decision gets logged with its reasoning.
- Learning is offline batch retraining on logged history - never live RL on real trades.
- Prove each stage before stacking the next. Backtest before anything that trades.
