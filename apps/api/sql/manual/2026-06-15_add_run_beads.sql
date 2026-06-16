-- nhi.2 Run lifecycle & bead correlation — run_beads link table.
-- create_all() creates NEW tables, so this runs automatically on a fresh DB; this
-- file documents the schema for environments where you apply SQL by hand.
-- agent_runs / agent_trace_events were added earlier (nhi.1.1).

CREATE TABLE IF NOT EXISTS run_beads (
    id                UUID PRIMARY KEY,
    run_id            UUID NOT NULL REFERENCES agent_runs (id) ON DELETE CASCADE,
    issue_id          UUID REFERENCES issues (id) ON DELETE SET NULL,
    bead_external_ref VARCHAR(255),
    claimed_at        TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_run_beads_run_id ON run_beads (run_id);
CREATE INDEX IF NOT EXISTS ix_run_beads_issue_id ON run_beads (issue_id);
CREATE INDEX IF NOT EXISTS ix_run_beads_bead_external_ref ON run_beads (bead_external_ref);
CREATE INDEX IF NOT EXISTS ix_run_beads_run_issue ON run_beads (run_id, issue_id);
