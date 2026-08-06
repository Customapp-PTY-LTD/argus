-- Whose trade is it: the bot's, a human's, or a plumbing test?
-- The trade record leads with origin='bot' — argus's own trading is the
-- product; everything else is scaffolding behind a filter.
alter table public.trades add column origin text not null default 'manual'
    check (origin in ('bot', 'manual', 'test'));

update public.trades set origin = 'test' where is_test = true;
update public.trades set origin = 'bot' where reason like 'PILOT%';
