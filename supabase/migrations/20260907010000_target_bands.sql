-- The Day Target grows into a full day policy, every band expressed
-- relative to daily_target so one number moves the whole set:
--
--   daily_target + daily_target_stretch  →  hard close, bank the day
--   daily_target                         →  SOFT stop: no new entries, but
--                                           open winners run for the stretch
--   daily_target - giveback%             →  once the target was reached, a
--                                           decayed day closes and banks
--   -(daily_target x loss%)              →  the loss floor: close and stand
--                                           down for the rest of the day
--
-- day_soft_on records "the target was reached today". It arms the give-back
-- band and keeps new entries off across a runner restart; like day_banked_on
-- it clears itself when the UTC date rolls.
alter table public.risk_settings
    add column daily_target_stretch numeric not null default 0,
    add column target_giveback_pct numeric not null default 20,
    add column target_loss_pct numeric not null default 50,
    add column day_soft_on date;
