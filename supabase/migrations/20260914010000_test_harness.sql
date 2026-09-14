-- The 60-trade test (control/reports/deep-review-20260914145432.md).
--
-- The deep review's central finding: not one of 138 trades ran the config
-- the walk-forward sweep supports. horizon_minutes has been 720 since
-- 2026-09-11 and the MANAGER closed 39 of 41 trades long before it - so
-- the live exit was never the backtested exit, and the test had not begun.
--
-- These three switches exist so the hypothesis can be frozen while it is
-- measured. All default to the current behaviour; the test turns them off.
alter table public.risk_settings
    -- Time-decay, velocity-take, giveback and profit-lock exits. Never
    -- backtested, and 39/41 of the live exits. Off => broker-side SL/TP
    -- and the horizon are the only exits, which is what the sweep scored.
    add column manager_exits boolean not null default true,
    -- Scout tier: sub-threshold trades at minimum size, "learning volume".
    -- 15 of 41 Era B trades were scout or probation: 3W/12L, -R150 - half
    -- the era's loss on trades the system itself said not to take.
    add column scout_enabled boolean not null default true,
    -- Probation: a playbook-banned setup re-tested at minimum size.
    add column probation_enabled boolean not null default true;
