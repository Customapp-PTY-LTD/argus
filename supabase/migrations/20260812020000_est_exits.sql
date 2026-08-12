-- Dollar-denominated exit estimates, computed by the runner from each
-- position's live dollar-per-point (exact for CFDs, no contract guessing).
alter table public.trades add column est_tp_usd numeric;
alter table public.trades add column est_sl_usd numeric;
