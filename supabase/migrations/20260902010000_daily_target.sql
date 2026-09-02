-- The Day Target: the mirror image of max_daily_loss. A day whose P&L
-- reaches +daily_target is BANKED - open bot positions are closed and no
-- new trade opens until 00:00 UTC. Unlike the learn-mode loss floor (a 2h
-- cooldown, because losses are tuition), a target hit ends the session in
-- BOTH guard modes: the whole point is to stop while ahead.
--   daily_target = 0 turns it off.
--   day_banked_on outlives a runner restart (launchd respawns it often),
--   and clears itself when the UTC date rolls over. The portal's "resume
--   today" clears it by hand, for when the target is raised mid-session.
alter table public.risk_settings
    add column daily_target numeric not null default 0,
    add column day_banked_on date;
