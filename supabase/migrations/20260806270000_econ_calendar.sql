-- US economic calendar: scheduled market movers (CPI, FOMC, NFP...).
-- Argus stands aside around high-impact releases; the portal shows what
-- will drive the market when.
create table public.econ_events (
    id bigint generated always as identity primary key,
    title text not null,
    country text not null,
    at timestamptz not null,
    impact text not null default 'Low',
    forecast text,
    previous text,
    updated_at timestamptz not null default now(),
    unique (title, at)
);
alter table public.econ_events enable row level security;
create policy "econ events authenticated read" on public.econ_events
    for select to authenticated using (true);
