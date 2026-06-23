-- Postgres consolidation final teardown — drop the dead agent_runs.dolt_snapshot column.
--
-- dolt_snapshot held the Dolt HEAD hash for spec-churn/staleness; P4 replaced it with
-- agent_runs.spec_revision_id (a DocumentRevision FK) and stopped populating it. No reader
-- remains. Destructive but idempotent (IF EXISTS); dated after the P4/P5 files so it applies
-- last. The model no longer declares the column, so create_all won't recreate it on a fresh DB.

ALTER TABLE agent_runs DROP COLUMN IF EXISTS dolt_snapshot;
