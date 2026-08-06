-- Users arrive: the portal goes behind Supabase Auth before it goes public.
-- All portal reads/writes now require a signed-in user; the bot is untouched
-- (service role bypasses RLS). This retires the pre-auth dev posture that
-- allowed anon writes to risk_settings / brain_settings / signal verdicts.

-- Reads: authenticated only
drop policy "anon read" on public.bot_status;
drop policy "anon read" on public.risk_settings;
drop policy "anon read" on public.signals;
drop policy "anon read" on public.decisions;
drop policy "anon read" on public.trades;
drop policy "anon read" on public.backtests;
drop policy "anon read" on public.account_snapshots;
drop policy "anon read" on public.market_candles;
drop policy "anon read" on public.brain_state;
drop policy "anon read" on public.brain_settings;

create policy "authenticated read" on public.bot_status for select to authenticated using (true);
create policy "authenticated read" on public.risk_settings for select to authenticated using (true);
create policy "authenticated read" on public.signals for select to authenticated using (true);
create policy "authenticated read" on public.decisions for select to authenticated using (true);
create policy "authenticated read" on public.trades for select to authenticated using (true);
create policy "authenticated read" on public.backtests for select to authenticated using (true);
create policy "authenticated read" on public.account_snapshots for select to authenticated using (true);
create policy "authenticated read" on public.market_candles for select to authenticated using (true);
create policy "authenticated read" on public.brain_state for select to authenticated using (true);
create policy "authenticated read" on public.brain_settings for select to authenticated using (true);

-- Writes the portal makes: authenticated only
drop policy "anon update risk settings (pre-auth dev)" on public.risk_settings;
drop policy "anon update brain settings (pre-auth dev)" on public.brain_settings;
drop policy "anon update signal verdicts (pre-auth dev)" on public.signals;

create policy "authenticated update risk settings" on public.risk_settings
    for update to authenticated using (true) with check (true);
create policy "authenticated update brain settings" on public.brain_settings
    for update to authenticated using (true) with check (true);
create policy "authenticated update signal verdicts" on public.signals
    for update to authenticated using (true) with check (true);
