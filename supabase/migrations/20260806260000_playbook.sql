-- The playbook: argus learns how to TRADE from its own record. Every bot
-- trade is fingerprinted by the chart setup it was taken in (side, trend,
-- structure); closed trades bank their P&L against that setup; setups with
-- a proven losing record get refused (logged as skip decisions).
create table public.playbook (
    setup_key text primary key,
    description text not null,
    trades integer not null default 0,
    wins integer not null default 0,
    total_pnl numeric not null default 0,
    updated_at timestamptz not null default now()
);
alter table public.playbook enable row level security;
create policy "playbook authenticated read" on public.playbook
    for select to authenticated using (true);

alter table public.trades add column setup_key text;
alter table public.trades add column learned_at timestamptz;

-- Structure joins the evidence blend (support/resistance/breakout reading).
alter table public.brain_settings add column w_structure numeric not null default 0.25;
