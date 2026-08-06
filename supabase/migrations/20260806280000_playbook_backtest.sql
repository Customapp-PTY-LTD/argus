-- The playbook keeps live and backtest records in separate columns —
-- simulated results never masquerade as broker-verified ones.
-- bt_return_pct is in percent (simulation has no broker fills to price in
-- dollars honestly).
alter table public.playbook add column bt_trades integer not null default 0;
alter table public.playbook add column bt_wins integer not null default 0;
alter table public.playbook add column bt_return_pct numeric not null default 0;
