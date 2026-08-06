-- Self-calibration: argus may adjust its own trade threshold from its
-- graded record (bounded, stepped, logged). Full weight retraining stays
-- offline per the ground rules - this is confidence calibration only.
alter table public.brain_settings add column self_tune boolean not null default true;
