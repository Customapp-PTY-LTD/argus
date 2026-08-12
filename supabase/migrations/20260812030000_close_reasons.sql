-- Human closes carry a why: one-tap canonical reasons, graded by reality
-- per category. The reason rides on the trade and its human_exit signal.
alter table public.trades add column close_reason text;
