-- Command queue: the portal files orders, the runner executes them.
-- First command kind: open_override — a human overrules the bot's
-- below-threshold refusal and trades its current lean anyway. Guardrails
-- (kill switch, allow-list, max positions) still bind at execution.
create table public.commands (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    kind text not null check (kind in ('open_override')),
    instrument text not null,
    side text check (side in ('long', 'short')),
    status text not null default 'pending' check (status in ('pending', 'done', 'rejected')),
    result text,
    processed_at timestamptz
);
create index commands_pending_idx on public.commands (status, at) where status = 'pending';

alter table public.commands enable row level security;
create policy "authenticated read" on public.commands for select to authenticated using (true);
create policy "authenticated insert" on public.commands for insert to authenticated with check (true);
