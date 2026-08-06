-- The bot's brain becomes visible and correctable.
--
-- brain_state: the current thinking per instrument, published every analysis
-- pass (even neutral) so the portal can show live reasoning.
-- brain_settings: the tunable parameters of that thinking - the human's
-- correction dial, read by the bot each pass.
-- signals.human_verdict: per-opinion agree/disagree from the human - labeled
-- data for Stage 6 offline retraining.

create table public.brain_state (
    symbol text primary key,
    at timestamptz not null default now(),
    score numeric not null,
    summary text not null,
    indicators jsonb
);
alter table public.brain_state enable row level security;
create policy "anon read" on public.brain_state for select using (true);

create table public.brain_settings (
    id int primary key default 1 check (id = 1),
    min_opinion numeric not null default 0.20,
    horizon_minutes int not null default 30,
    cooldown_minutes int not null default 15,
    w_trend numeric not null default 0.50,
    w_rsi numeric not null default 0.25,
    w_momentum numeric not null default 0.25,
    updated_at timestamptz not null default now()
);
alter table public.brain_settings enable row level security;
create policy "anon read" on public.brain_settings for select using (true);
-- Dev-only until auth lands: corrections come from the portal's anon key.
create policy "anon update brain settings (pre-auth dev)" on public.brain_settings
    for update using (true) with check (true);
insert into public.brain_settings (id) values (1);

alter table public.signals add column human_verdict text
    check (human_verdict in ('agree', 'disagree'));
alter table public.signals add column human_note text;
create policy "anon update signal verdicts (pre-auth dev)" on public.signals
    for update using (true) with check (true);
