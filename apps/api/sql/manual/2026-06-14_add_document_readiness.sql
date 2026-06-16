-- F13 Spec Gate & Lock — nhi.13.1
-- Adds the human-owned spec readiness lifecycle column to documents.
--
-- Context: this project's dev/prod DBs are managed by SQLAlchemy create_all(),
-- which only CREATES missing tables and never ALTERs existing ones. The
-- `documents` table already exists, so this column must be applied manually
-- (alembic is bypassed). Idempotent: safe to re-run.
--
-- Values come from app.models.document.SpecReadiness:
--   draft | in_review | needs_rework | agent_ready | in_progress | done

ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS readiness VARCHAR(32) NOT NULL DEFAULT 'draft';

CREATE INDEX IF NOT EXISTS ix_documents_readiness ON documents (readiness);
