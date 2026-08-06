-- Market knowledge base: OHLC candles per instrument. The runner records
-- these continuously; Stage 3 backtests and Stage 4 technical signals train
-- on them. Collection is not trading logic - no gate applies.
create table public.market_candles (
    id bigint generated always as identity primary key,
    symbol text not null,
    timeframe text not null,
    time timestamptz not null,
    open numeric not null,
    high numeric not null,
    low numeric not null,
    close numeric not null,
    tick_volume numeric,
    unique (symbol, timeframe, time)
);
create index market_candles_lookup on public.market_candles (symbol, timeframe, time desc);

alter table public.market_candles enable row level security;
create policy "anon read" on public.market_candles for select using (true);
