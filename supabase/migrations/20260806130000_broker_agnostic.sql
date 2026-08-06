-- Platform pivot (decision log 2026-08-06): OANDA v20 replaces the MT5/MetaApi
-- path for the demo phase. The status flag becomes broker-agnostic.
alter table public.bot_status rename column mt5_connected to broker_connected;
