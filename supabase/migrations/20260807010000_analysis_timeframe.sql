-- The analyzer's bar size is part of the configuration the sweep optimizes;
-- live must run the same bars the winning config was tested on.
alter table public.brain_settings add column analysis_timeframe text not null default '1m';
update public.brain_settings set analysis_timeframe = '15m' where id = 1;
