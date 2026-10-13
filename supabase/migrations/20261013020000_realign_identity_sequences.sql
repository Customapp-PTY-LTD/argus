-- Realign identity sequences after a restore.
--
-- Restoring explicit ids does not advance the backing sequence: it still
-- sits at 1 while the restored rows run into the hundreds of thousands. The
-- bot's very next insert would then collide on the primary key, and would
-- keep colliding until the sequence crawled past the restored maximum.
--
-- setval to max(id) so new rows continue after the restored data. Safe to
-- re-run, and a no-op on an empty table.

do $$
declare
  t text;
  seq text;
  maxid bigint;
begin
  foreach t in array array['account_snapshots','backtests','commands','decisions',
                           'econ_events','market_candles','reviews','signals','trades']
  loop
    seq := pg_get_serial_sequence('public.' || t, 'id');
    if seq is null then
      continue;
    end if;
    execute format('select coalesce(max(id), 0) from public.%I', t) into maxid;
    if maxid > 0 then
      perform setval(seq, maxid);
      raise notice 'realigned %: next id after %', t, maxid;
    end if;
  end loop;
end $$;
