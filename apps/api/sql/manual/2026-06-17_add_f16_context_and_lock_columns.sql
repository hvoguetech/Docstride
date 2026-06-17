-- F16 spec-governance hardening — bead rma
-- Backfills the columns F16 (and the context supply chain) added to PRE-EXISTING
-- tables. create_all() only CREATES missing tables; it never ALTERs an existing one,
-- so on any database initialized before these columns landed (the dev DB, and prod
-- after its first deploy) they are absent and the F16 enforcement + retrieval paths
-- 500. New tables (spec_sections, acceptance_criteria, document_chunks) are handled by
-- create_all and are intentionally not repeated here. Idempotent: safe to re-run.
--
-- Enum values mirror app.models.document.ContextType / ContextStatus. Because the
-- `documents` table already exists, create_all never emitted these enum types either,
-- so they are created here (guarded) before the columns that use them.

DO $$ BEGIN
    CREATE TYPE context_type AS ENUM ('durable_knowledge', 'decision', 'working_state', 'transcript');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE context_status AS ENUM ('active', 'superseded', 'deprecated');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- documents: context supply chain (type/status/provenance/expiry) + verification + supersede
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS context_type context_type NOT NULL DEFAULT 'durable_knowledge',
    ADD COLUMN IF NOT EXISTS context_status context_status NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS authored_by_type VARCHAR(20) NOT NULL DEFAULT 'human',
    ADD COLUMN IF NOT EXISTS source_session_id VARCHAR(128),
    ADD COLUMN IF NOT EXISTS derived_from JSON,
    ADD COLUMN IF NOT EXISTS confidence DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS verified_by_human BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS verified_by_id UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS verified_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS supersedes_id UUID REFERENCES documents(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS ix_documents_context_type ON documents (context_type);
CREATE INDEX IF NOT EXISTS ix_documents_context_status ON documents (context_status);
CREATE INDEX IF NOT EXISTS ix_documents_source_session_id ON documents (source_session_id);
CREATE INDEX IF NOT EXISTS ix_documents_supersedes_id ON documents (supersedes_id);

-- issues: spec lock (the close gate's must-hold-lock check reads these)
ALTER TABLE issues
    ADD COLUMN IF NOT EXISTS is_locked BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS locked_by_id UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS locked_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS lock_reason VARCHAR(500);

-- milestones / workspaces: external linkage + agent webhook delivery
ALTER TABLE milestones
    ADD COLUMN IF NOT EXISTS external_ref VARCHAR(128);
CREATE INDEX IF NOT EXISTS ix_milestones_external_ref ON milestones (external_ref);

ALTER TABLE workspaces
    ADD COLUMN IF NOT EXISTS agent_webhook_url VARCHAR(500),
    ADD COLUMN IF NOT EXISTS agent_webhook_secret VARCHAR(200);
