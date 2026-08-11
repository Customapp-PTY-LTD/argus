-- Trade inspector: humans can retune a live position's exits, close it,
-- or annotate it. Commands widen to carry a payload; trades gain a note.
alter table public.commands drop constraint commands_kind_check;
alter table public.commands add constraint commands_kind_check
    check (kind in ('open_override', 'modify_position', 'close_position'));
alter table public.commands add column payload jsonb;
alter table public.trades add column note text;
create policy "trades note update" on public.trades
    for update to authenticated using (true) with check (true);
