-- Risk profile grows default exits: every trade gets a broker-side stop-loss
-- and take-profit derived from these percentages unless explicitly overridden
-- at order time. Editable from the portal's Risk & Settings page.
alter table public.risk_settings add column default_sl_pct numeric not null default 0.5;
alter table public.risk_settings add column default_tp_pct numeric not null default 0.75;
