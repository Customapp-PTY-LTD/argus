-- Test trades are infrastructure, not performance. A deliberate plumbing
-- round-trip must never count as a win or a loss in the record - it stays
-- visible in the table, labeled as a test, and excluded from every stat.
alter table public.trades add column is_test boolean not null default false;

-- The Stage 1 pipeline-proof trade: opened and closed within a minute on
-- purpose, cost one spread. A test by intent and by record.
update public.trades set is_test = true where ref = '4869151605';
