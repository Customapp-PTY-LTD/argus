-- Exposure lever: argus sizes every self-directed trade at broker minimum
-- volume x this multiplier. 10x targets ~$50/day on the demo (yesterday's
-- best 6h trade: +$5.31 at 1x). Losses scale identically - that is the deal.
alter table public.risk_settings add column lot_multiplier numeric not null default 1;
update public.risk_settings set lot_multiplier = 10 where id = 1;
