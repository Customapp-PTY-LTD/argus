-- 2026-11-08: switch for the Bollinger band-fade signal source (src/argus/bands.py,
-- analysis.maybe_emit_bands). OFF by default: the runner only calls the emitter when
-- this is true, and treats a missing column as off, so code may deploy before this
-- migration is applied. Turn it on only after the backtest numbers in
-- control/decision-log.md justify it. The VIX regime input (vix.py, critic WARN) does
-- not depend on this flag.
alter table risk_settings
    add column if not exists bands_enabled boolean not null default false;
