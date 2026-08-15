-- Point-based exits (the user's own scalping scale): S&P moves in decimals
-- so ~2pts; Dow/Nasdaq ~18pts. Stops at 1.5x the target - small-skim,
-- high-win-rate geometry. Percent exits remain the fallback.
alter table public.risk_settings add column point_exits jsonb;
update public.risk_settings set point_exits = '{
  "US500m": {"tp": 2.0,  "sl": 3.0},
  "US30m":  {"tp": 18.0, "sl": 27.0},
  "USTECm": {"tp": 18.0, "sl": 27.0}
}'::jsonb where id = 1;
