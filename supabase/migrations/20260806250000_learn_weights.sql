-- Chart-analysis learning: argus may re-weight its own evidence blend
-- (trend / RSI / momentum) from its graded record. Batch pass over logged
-- outcomes, bounded steps, every move logged as a decision.
alter table public.brain_settings add column learn_weights boolean not null default true;
