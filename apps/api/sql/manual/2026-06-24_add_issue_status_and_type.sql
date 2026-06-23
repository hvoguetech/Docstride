-- Postgres consolidation P3 — issues.status + issues.type (replaces the Dolt bead
-- status/issue_type; see docs/postgres-consolidation-plan.md §9 decisions).
--
-- create_all never ALTERs an existing table, so these live here as ADD COLUMN IF NOT
-- EXISTS (the model columns let a FRESH create_all DB get them). Stored as lowercase
-- VARCHAR to match the dashboard/_bead_column comparisons — the SQLAlchemy Enum 'state'
-- column persists UPPERCASE member names ('OPEN'/'CLOSED'), hence a separate lowercase
-- 'status' column. Dated 2026-06-24 so it sorts AFTER 2026-06-23_add_issue_events.sql
-- (apply_manual_sql runs files in filename order).

ALTER TABLE issues
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'open',
    ADD COLUMN IF NOT EXISTS type   VARCHAR(20) NOT NULL DEFAULT 'task';

CREATE INDEX IF NOT EXISTS ix_issues_status ON issues (status);
CREATE INDEX IF NOT EXISTS ix_issues_type   ON issues (type);

-- Backfill status from the existing enum 'state' for rows that predate this column.
-- NOTE: issues.state is a SQLAlchemy Enum(IssueState) and persists the member NAME, so
-- the on-disk value is UPPERCASE 'CLOSED' — the WHERE must match 'CLOSED', not 'closed',
-- or the backfill silently no-ops.
UPDATE issues SET status = 'closed' WHERE state = 'CLOSED' AND status = 'open';
