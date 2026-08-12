-- The Day Guard: per-trade rules protect trades; this protects the DAY.
-- 1. max_daily_loss: day P&L at or below -X closes everything and stands
--    down until 00:00 UTC.
-- 2. bank-the-day: a day that peaked >= +$50 and gave half back gets
--    closed out and banked - a green day must not become a red one.
alter table public.risk_settings add column max_daily_loss numeric not null default 150;
