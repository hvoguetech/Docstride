"""kb.decisions: link spec_mcq decisions to their spec (document_id + spec_title + spec_ref).

The runtime NL->SQL layer (/kb/ask, kb_query) answers questions over the kb.* views. kb.decisions
(from 0103) carried repo/workspace scope but NOT which spec a `spec_mcq` decision came from — so
"what did we decide for the checkout spec?" couldn't be answered and results read context-free.

This resolves a spec-clarifying-MCQ decision back to its spec: decisions.source_ref (= SpecQuestion.id
for source='spec_mcq') -> spec_questions -> documents, exposing document_id, spec_title, spec_ref.
Additive columns only (CREATE OR REPLACE appends them); other decision sources get NULLs. Idempotent
+ guarded for fresh/CI DBs where the kb schema isn't present.

Revision ID: 0127
Revises: 0126
"""

from alembic import op
import sqlalchemy as sa

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None


def _kb_schema_exists() -> bool:
    return op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.schemata WHERE schema_name = 'kb'")).first() is not None


# New definition — original 0103 columns unchanged + spec linkage appended (CREATE OR REPLACE only
# allows ADDING trailing columns, so column order/names above must match 0103 exactly).
_VIEW_WITH_SPEC = """
CREATE OR REPLACE VIEW kb.decisions WITH (security_barrier=true) AS
SELECT d.id, d.header, d.prompt, d.status, d.source, d.multi_select, d.rationale,
       d.owner_id, ow.username AS owner_username,
       d.decided_by, db.username AS decided_by_username, d.decided_at,
       d.repository_id, d.workspace_id, d.run_id, d.created_at, d.updated_at,
       sq.document_id AS document_id, doc.title AS spec_title, sq.ref AS spec_ref
FROM decisions d
LEFT JOIN users ow ON ow.id = d.owner_id
LEFT JOIN users db ON db.id = d.decided_by
LEFT JOIN spec_questions sq ON d.source = 'spec_mcq' AND sq.id::text = d.source_ref
LEFT JOIN documents doc ON doc.id = sq.document_id
WHERE d.repository_id = NULLIF(current_setting('app.repo_id', true), '')::uuid
   OR d.workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid;
"""

# Original 0103 definition (for downgrade — removing columns needs DROP + recreate).
_VIEW_0103 = """
CREATE VIEW kb.decisions WITH (security_barrier=true) AS
SELECT d.id, d.header, d.prompt, d.status, d.source, d.multi_select, d.rationale,
       d.owner_id, ow.username AS owner_username,
       d.decided_by, db.username AS decided_by_username, d.decided_at,
       d.repository_id, d.workspace_id, d.run_id, d.created_at, d.updated_at
FROM decisions d
LEFT JOIN users ow ON ow.id = d.owner_id
LEFT JOIN users db ON db.id = d.decided_by
WHERE d.repository_id = NULLIF(current_setting('app.repo_id', true), '')::uuid
   OR d.workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid;
"""

_REGRANT = (
    "DO $$ BEGIN GRANT SELECT ON kb.decisions TO kb_readonly; "
    "EXCEPTION WHEN undefined_object OR insufficient_privilege THEN NULL; END $$;"
)


def upgrade() -> None:
    if not _kb_schema_exists():
        return
    op.execute(_VIEW_WITH_SPEC)   # CREATE OR REPLACE preserves grants; re-grant best-effort anyway
    op.execute(_REGRANT)


def downgrade() -> None:
    if not _kb_schema_exists():
        return
    op.execute("DROP VIEW IF EXISTS kb.decisions;")  # can't drop columns via CREATE OR REPLACE
    op.execute(_VIEW_0103)
    op.execute(_REGRANT)
