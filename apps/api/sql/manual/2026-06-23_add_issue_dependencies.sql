-- Postgres consolidation P1 — issue dependency graph (replaces the Dolt `dependencies`
-- table + `ready_issues` view; see docs/postgres-consolidation-plan.md §2.1).
--
-- create_all() is the authoritative path and always runs first
-- (provision_schema -> create_tables -> apply_manual_sql), so once it has created the
-- table, the CREATE ... IF NOT EXISTS statements below short-circuit. This file is the
-- hand-applied safety-net / schema documentation for environments where create_all is
-- not run. The index names and the uq_/ck_ constraint names match what create_all emits
-- (so there are no duplicate indexes); PK/FK constraints are left unnamed here and so
-- get Postgres' default names rather than the model's naming-convention names — that is
-- cosmetic only (the objects are functionally identical).
--
-- NOTE: this is a CREATE-only file. Any *future* change to issue_dependencies (a new
-- column/constraint) must ship as a separate dated `ALTER TABLE ... IF NOT EXISTS` file
-- — editing the CREATE block here would no-op against any DB that already has the table.
--
-- Semantics: a row (issue_id=A, depends_on_issue_id=B, type='blocks') means B blocks A
-- (A depends on B). A is not "ready" until B is closed.

CREATE TABLE IF NOT EXISTS issue_dependencies (
    id                   UUID PRIMARY KEY,
    issue_id             UUID NOT NULL REFERENCES issues (id) ON DELETE CASCADE,
    depends_on_issue_id  UUID NOT NULL REFERENCES issues (id) ON DELETE CASCADE,
    type                 VARCHAR(32) NOT NULL DEFAULT 'blocks',
    created_by           UUID REFERENCES users (id),
    created_at           TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_issue_dependencies_edge UNIQUE (issue_id, depends_on_issue_id, type),
    CONSTRAINT ck_issue_dependencies_no_self CHECK (issue_id <> depends_on_issue_id)
);

CREATE INDEX IF NOT EXISTS ix_issue_dependencies_issue_id
    ON issue_dependencies (issue_id);
CREATE INDEX IF NOT EXISTS ix_issue_dependencies_depends_on_issue_id
    ON issue_dependencies (depends_on_issue_id);
