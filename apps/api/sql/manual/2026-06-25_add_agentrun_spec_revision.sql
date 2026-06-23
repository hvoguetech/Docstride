-- Postgres consolidation P4 — agent_runs.spec_revision_id (the Postgres staleness/churn
-- anchor; replaces the deprecated dolt_snapshot). See docs/postgres-consolidation-plan.md §9.3.
--
-- create_all builds this column from the AgentRun model on a fresh DB; this ALTER adds it to
-- existing DBs (create_all never ALTERs). Dated 2026-06-25 so it sorts after the P3 file.
-- Records the DocumentRevision the run's linked spec was at when the run bound its bead;
-- staleness = this != Document.current_revision_id, churn = diff two runs' revisions.

ALTER TABLE agent_runs
    ADD COLUMN IF NOT EXISTS spec_revision_id UUID
        REFERENCES document_revisions (id) ON DELETE SET NULL;
