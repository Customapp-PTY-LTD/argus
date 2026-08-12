-- Two named regimes, so learning and protecting stop fighting each other:
--   learn: demo phase - trade freely, losses are tuition. Only a
--          catastrophic floor (3x max_daily_loss) trips, with a 2h cooldown
--          instead of losing the day. Bank-the-day is OFF.
--   prove: pre-go-live rehearsal under real-money discipline - full Day
--          Guard as built. Stage 7 requires sustained green under 'prove'.
alter table public.risk_settings add column guard_mode text not null default 'learn'
    check (guard_mode in ('learn', 'prove'));
