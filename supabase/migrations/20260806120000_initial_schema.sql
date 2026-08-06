-- Argus initial schema: everything the bot writes and the watch desk reads.
-- Writes come from the bot via service_role (bypasses RLS); the portal reads
-- with the anon key. Until auth lands, anon may also UPDATE risk_settings
-- (the portal's Risk & Settings form) — a dev-only posture, logged in
-- control/decision-log.md, to be locked down when auth arrives.

-- ── Singleton: bot status (heartbeat) ────────────────────────────────────
create table public.bot_status (
    id int primary key default 1 check (id = 1),
    state text not null default 'standby' check (state in ('running', 'standby', 'paused', 'error')),
    stage text not null default 'Pre-Stage 1',
    mode text not null default 'paper' check (mode = 'paper'),  -- ground rule: no real money
    broker text,
    mt5_connected boolean not null default false,
    news_feed_connected boolean not null default false,
    last_heartbeat timestamptz,
    updated_at timestamptz not null default now()
);

-- ── Singleton: risk parameters the decision engine must respect ──────────
create table public.risk_settings (
    id int primary key default 1 check (id = 1),
    risk_per_trade_pct numeric not null default 1.0,
    max_daily_loss_pct numeric not null default 3.0,
    max_open_positions int not null default 3,
    sentiment_threshold numeric not null default 0.45,
    instruments text[] not null default '{EURUSD,GBPUSD,USDJPY,XAUUSD}',
    trading_window_start text not null default '07:00',
    trading_window_end text not null default '21:00',
    trading_window_tz text not null default 'UTC',
    kill_switch boolean not null default false,
    updated_at timestamptz not null default now()
);

-- ── Stage 2: scored headlines ────────────────────────────────────────────
create table public.signals (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    source text not null,
    headline text not null,
    instruments text[] not null default '{}',
    score numeric not null check (score >= -1 and score <= 1),
    actioned boolean not null default false,
    raw jsonb
);
create index signals_at_idx on public.signals (at desc);

-- ── Stage 4: every decision, with reasoning ──────────────────────────────
create table public.decisions (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    instrument text not null,
    action text not null check (action in ('open-long', 'open-short', 'close', 'hold', 'skip')),
    detail text not null,
    signal_id bigint references public.signals (id),
    raw jsonb
);
create index decisions_at_idx on public.decisions (at desc);

-- ── Stage 4: trades. closed_at null = open position ─────────────────────
create table public.trades (
    id bigint generated always as identity primary key,
    ref text unique not null,
    instrument text not null,
    side text not null check (side in ('long', 'short')),
    lots numeric not null,
    entry numeric not null,
    exit numeric,
    pnl numeric,                          -- account currency
    currency text not null default 'ZAR',
    opened_at timestamptz not null default now(),
    closed_at timestamptz,
    hold_hours numeric,
    reason text not null,
    decision_id bigint references public.decisions (id)
);
create index trades_closed_at_idx on public.trades (closed_at desc nulls first);

-- ── Stage 3: backtest runs, honest verdicts included ─────────────────────
create table public.backtests (
    id bigint generated always as identity primary key,
    ref text unique,
    ran_at timestamptz not null default now(),
    label text not null,
    period text,
    instruments text[] not null default '{}',
    config text,
    trades int,
    win_rate numeric,
    total_return numeric,
    max_drawdown numeric,
    sharpe numeric,
    verdict text,
    note text
);

-- ── Account snapshots (bot polls MT5 and records these) ──────────────────
create table public.account_snapshots (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    currency text not null default 'ZAR',
    balance numeric not null,
    equity numeric not null,
    margin_used numeric not null default 0,
    open_pnl numeric not null default 0,
    today_pnl numeric not null default 0,
    broker text
);
create index account_snapshots_at_idx on public.account_snapshots (at desc);

-- ── RLS: anon reads everything, writes only via service_role ─────────────
alter table public.bot_status enable row level security;
alter table public.risk_settings enable row level security;
alter table public.signals enable row level security;
alter table public.decisions enable row level security;
alter table public.trades enable row level security;
alter table public.backtests enable row level security;
alter table public.account_snapshots enable row level security;

create policy "anon read" on public.bot_status for select using (true);
create policy "anon read" on public.risk_settings for select using (true);
create policy "anon read" on public.signals for select using (true);
create policy "anon read" on public.decisions for select using (true);
create policy "anon read" on public.trades for select using (true);
create policy "anon read" on public.backtests for select using (true);
create policy "anon read" on public.account_snapshots for select using (true);

-- Dev-only until auth lands: the portal saves risk settings with the anon key.
create policy "anon update risk settings (pre-auth dev)" on public.risk_settings
    for update using (true) with check (true);

-- ── Seed the singletons ───────────────────────────────────────────────────
insert into public.bot_status (id, state, stage) values (1, 'standby', 'Pre-Stage 1');
insert into public.risk_settings (id) values (1);
