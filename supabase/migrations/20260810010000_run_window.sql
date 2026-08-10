-- Run window: the bot takes NEW trades only inside [run_start, run_end].
-- Null bounds mean indefinite. Open positions are always managed regardless
-- - a schedule must never orphan a live trade.
alter table public.risk_settings add column run_start timestamptz;
alter table public.risk_settings add column run_end timestamptz;
