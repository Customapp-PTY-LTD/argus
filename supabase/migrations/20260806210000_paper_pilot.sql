-- Paper pilot (deliberate Stage-3-gate override, decision log 2026-08-06):
-- the bot may trade its own technical signals on the DEMO account.
-- pilot_min_score: only strong opinions trade (|score| >= this).
-- max_open_positions raised to 6 so the pilot has room alongside the
-- manual until-close test positions.
alter table public.risk_settings add column pilot_enabled boolean not null default false;
alter table public.risk_settings add column pilot_min_score numeric not null default 0.5;
update public.risk_settings set pilot_enabled = true, max_open_positions = 6 where id = 1;
