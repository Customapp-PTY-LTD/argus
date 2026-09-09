-- Two layers of supervision, plus the brakes yesterday's -R1,317 drawdown
-- proved were missing (control/decision-log.md 2026-09-09).
--
-- The lesson that drove this: on 2026-09-09 the Dow fell 266 points, the
-- book was 100% short, and the bot still lost R472 - because the stop (27
-- pts) sat inside the day's noise while the target (18 pts) was smaller
-- still. Direction right, geometry wrong. An inverted risk:reward is a
-- STATIC fact about a trade; nothing intelligent is needed to refuse it.

alter table public.risk_settings
    -- Durable learn-mode cooldown. It lived on the Runner instance, and
    -- launchd respawns the runner constantly, so a restart forgot it and
    -- the guard re-fired (twice on 2026-09-09).
    add column cooldown_until timestamptz,
    -- Account-level brake. Every other guard resets at 00:00 UTC, so a
    -- -R500 day was permitted every day, forever. This one does not reset.
    add column max_drawdown_pct numeric not null default 0,   -- 0 = off
    add column equity_peak numeric,                           -- high-water mark
    -- Frequency cap: 2026-09-08 ran 66 trades at negative expectancy.
    add column max_trades_per_day integer not null default 0, -- 0 = off
    -- Layer 1 of the supervisor. On by default: its checks are all facts.
    add column critic_enabled boolean not null default true,
    -- A stop closer than this multiple of the median range over one
    -- holding period is inside the noise (NOT the 1m ATR - see critic.py).
    add column critic_min_stop_atr numeric not null default 0.75,
    -- Refuse a trade risking more than this share of equity.
    add column critic_max_risk_pct numeric not null default 2.0;

-- The critic's findings. Layer 1 (pretrade) writes a row for every veto;
-- layer 2 (session) writes the judgement review. No trading authority of
-- its own - a 'block' row means the pilot already refused the trade.
create table public.reviews (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    layer text not null check (layer in ('pretrade', 'session')),
    severity text not null check (severity in ('info', 'warn', 'block')),
    check_name text not null,
    instrument text,
    finding text not null,
    evidence jsonb,
    signal_id bigint references public.signals (id)
);
create index reviews_at_idx on public.reviews (at desc);
create index reviews_check_idx on public.reviews (check_name, at desc);

alter table public.reviews enable row level security;
create policy "authenticated read" on public.reviews
    for select to authenticated using (true);
