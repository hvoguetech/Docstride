-- Postgres consolidation P2 — issue activity/event log (replaces the Dolt `events`
-- table + services/beads.emit_event; see docs/postgres-consolidation-plan.md §2.2).
--
-- create_all() is the authoritative path and runs first, so these CREATE ... IF NOT
-- EXISTS statements short-circuit once it has built the table from the IssueEvent model.
-- This file is the hand-applied safety-net / schema documentation; index names match
-- what create_all emits. PK/FK constraints are intentionally left unnamed here and get
-- Postgres' default names (issue_events_pkey, issue_events_*_fkey) rather than the model's
-- naming-convention names (pk_issue_events, fk_issue_events_*) — cosmetic only; create_all
-- is canonical. A future change to issue_events must ship as a separate dated ALTER file
-- (editing this CREATE block would no-op against an existing table).
--
-- issue_id is NULLABLE so an event for a bead with no Postgres mirror is still logged
-- (bead_external_ref preserves the raw bead id). payload (JSONB) holds the old/new/comment
-- values the Dolt events table kept as discrete columns.

CREATE TABLE IF NOT EXISTS issue_events (
    id                 UUID PRIMARY KEY,
    issue_id           UUID REFERENCES issues (id) ON DELETE CASCADE,
    repository_id      UUID REFERENCES repositories (id) ON DELETE CASCADE,
    event_type         VARCHAR(64) NOT NULL,
    actor_id           UUID REFERENCES users (id),
    actor_name         VARCHAR(255),
    bead_external_ref  VARCHAR(128),
    payload            JSONB,
    created_at         TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_issue_events_bead_external_ref
    ON issue_events (bead_external_ref);
CREATE INDEX IF NOT EXISTS ix_issue_events_issue_created
    ON issue_events (issue_id, created_at);
CREATE INDEX IF NOT EXISTS ix_issue_events_repo_created
    ON issue_events (repository_id, created_at);
