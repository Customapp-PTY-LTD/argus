-- "Only during the open": when set, new trades happen only inside the US
-- cash session (09:30-16:00 America/New_York, weekdays) - DST-aware on the
-- bot side. Combines with the one-shot run window; open positions are
-- always managed regardless.
alter table public.risk_settings add column session_only boolean not null default false;
