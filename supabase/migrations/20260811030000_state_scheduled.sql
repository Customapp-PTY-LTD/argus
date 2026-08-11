-- 'scheduled' joined the bot's states (run window / session-only gating)
-- but the check constraint still whitelisted the original three - every
-- heartbeat wrote HTTP 400 while scheduled, starving the pulse and looping
-- the watchdog. Widen the whitelist.
alter table public.bot_status drop constraint if exists bot_status_state_check;
alter table public.bot_status add constraint bot_status_state_check
    check (state in ('running', 'paused', 'standby', 'scheduled'));
