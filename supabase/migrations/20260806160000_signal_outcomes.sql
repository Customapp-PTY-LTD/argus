-- The learning substrate: signals become graded predictions.
-- kind: 'news' (Stage 2) or 'technical' (chart-trend analysis).
-- A technical signal predicts direction over horizon_minutes; once the
-- horizon passes, the bot writes back what the market actually did.
alter table public.signals add column kind text not null default 'news';
alter table public.signals add column horizon_minutes int;
alter table public.signals add column outcome_return numeric;
alter table public.signals add column outcome_correct boolean;
alter table public.signals add column outcome_at timestamptz;

create index signals_ungraded_idx on public.signals (kind, at)
    where outcome_at is null;
