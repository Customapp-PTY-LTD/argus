-- Trade lifecycle hardening: stops and targets ride on the trade record.
alter table public.trades add column sl numeric;
alter table public.trades add column tp numeric;
