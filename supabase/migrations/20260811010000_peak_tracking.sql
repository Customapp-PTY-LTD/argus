-- Peak-profit tracking per trade: the protect rules ("never let a winner
-- become a loser") need to remember the best the trade has been, and it
-- must survive runner restarts.
alter table public.trades add column peak_pct numeric not null default 0;
