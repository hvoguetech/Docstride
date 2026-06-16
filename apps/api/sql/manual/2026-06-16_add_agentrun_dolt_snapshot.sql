-- nhi.15.3 Spec-churn enrichment — per-attempt Dolt snapshot on agent_runs.
-- agent_runs already exists (added in nhi.1.1), so create_all() will NOT add this
-- column to an existing table. Apply this ALTER by hand on environments that have
-- already created agent_runs; a fresh DB picks it up via the updated model.
--
-- dolt_snapshot holds the Dolt HEAD commit hash captured when the run bound its bead.
-- Diffing two runs' snapshots via dolt_diff(from, to, 'issues') shows how the spec
-- changed between attempts (the Dolt half of rework diagnostics).

ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS dolt_snapshot VARCHAR(64);
