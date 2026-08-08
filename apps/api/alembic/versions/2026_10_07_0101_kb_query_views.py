"""Knowledgebase query layer: read-only, tenant-scoped kb.* views + kb_readonly role.

Powers runtime NL->SQL over the structured project graph (services/kb_query.py): the LLM writes
SELECTs against these views, which are the ONLY relations it may touch. Two safety layers:

  1. Every view filters to the caller's tenant via a session GUC
     (``NULLIF(current_setting('app.repo_id', true),'')::uuid``) — unset GUC => NULL => no rows
     (fail-closed). Documents/comments also honor ``app.workspace_id`` for workspace-shared docs.
     ``security_barrier=true`` stops the planner from leaking rows via pushed-down functions.
  2. A ``kb_readonly`` NOLOGIN role granted SELECT on kb.* only (no base-table grants, no writes).
     The executor does ``SET ROLE kb_readonly`` so even a validator bypass can't escape read-only /
     tenant scope. Role creation is best-effort: if the deploy DB user lacks CREATEROLE the block is
     skipped and kb_query falls back to its SELECT-only validator + these scoped views.

Usernames are denormalized into each view (author/resolver/reviewer) so the model needn't join a
global users table — which also avoids exposing user PII or cross-tenant user rows.

Revision ID: 0101
Revises: 0100
"""

from alembic import op


revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None

_REPO = "NULLIF(current_setting('app.repo_id', true), '')::uuid"
_WS = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"

_VIEWS = {
    "issues": f"""
        SELECT i.id, i.number, i.title, i.body, i.state, i.priority, i.status, i.type,
               i.repository_id, i.author_id, au.username AS author_username,
               i.milestone_id, i.closed_at, i.created_at, i.updated_at
        FROM issues i
        LEFT JOIN users au ON au.id = i.author_id
        WHERE i.repository_id = {_REPO}
    """,
    "issue_comments": f"""
        SELECT c.id, c.issue_id, i.number AS issue_number, i.title AS issue_title,
               i.repository_id, c.author_id, au.username AS author_username,
               c.body, c.created_at, c.updated_at
        FROM comments c
        JOIN issues i ON i.id = c.issue_id
        LEFT JOIN users au ON au.id = c.author_id
        WHERE i.repository_id = {_REPO}
    """,
    "documents": f"""
        SELECT d.id, d.title, d.context_type, d.readiness, d.repository_id, d.workspace_id,
               d.author_id, au.username AS author_username, d.created_at, d.updated_at
        FROM documents d
        LEFT JOIN users au ON au.id = d.author_id
        WHERE d.repository_id = {_REPO} OR d.workspace_id = {_WS}
    """,
    "document_comments": f"""
        SELECT dc.id, dc.document_id, d.title AS document_title, d.repository_id,
               dc.author_id, au.username AS author_username, dc.body,
               dc.section_ref, dc.line_start, dc.line_end,
               dc.resolved, dc.resolved_by_id, ru.username AS resolved_by_username,
               dc.resolved_at, dc.revision_number, dc.created_at
        FROM document_comments dc
        JOIN documents d ON d.id = dc.document_id
        LEFT JOIN users au ON au.id = dc.author_id
        LEFT JOIN users ru ON ru.id = dc.resolved_by_id
        WHERE d.repository_id = {_REPO} OR d.workspace_id = {_WS}
    """,
    "document_reviews": f"""
        SELECT r.id, r.document_id, d.title AS document_title, d.repository_id,
               r.reviewer_id, rv.username AS reviewer_username,
               r.requested_by_id, rq.username AS requested_by_username,
               r.status, r.revision_number, r.created_at, r.updated_at
        FROM document_reviews r
        JOIN documents d ON d.id = r.document_id
        LEFT JOIN users rv ON rv.id = r.reviewer_id
        LEFT JOIN users rq ON rq.id = r.requested_by_id
        WHERE d.repository_id = {_REPO}
    """,
    "spec_sections": f"""
        SELECT s.id, s.title, s.document_id, d.title AS document_title, d.repository_id,
               s.assigned_agent, s.linked_issue_id, s.position, s.level
        FROM spec_sections s
        JOIN documents d ON d.id = s.document_id
        WHERE d.repository_id = {_REPO}
    """,
    "acceptance_criteria": f"""
        SELECT ac.id, ac.ref, ac.description, ac.status, ac.category,
               ac.section_id, s.title AS section_title, s.linked_issue_id,
               s.document_id, d.title AS document_title, d.repository_id, ac.created_at
        FROM acceptance_criteria ac
        JOIN spec_sections s ON s.id = ac.section_id
        JOIN documents d ON d.id = s.document_id
        WHERE d.repository_id = {_REPO}
    """,
    "activity": f"""
        SELECT e.id, e.event_type, e.actor_id, e.actor_name, e.issue_id,
               i.number AS issue_number, e.repository_id, e.payload, e.created_at
        FROM issue_events e
        LEFT JOIN issues i ON i.id = e.issue_id
        WHERE e.repository_id = {_REPO}
    """,
    "mentions": f"""
        SELECT m.id, m.source_type, m.source_id, m.repository_id, m.workspace_id,
               m.mentioned_user_id, mu.username AS mentioned_username,
               m.author_id, au.username AS author_username, m.is_read, m.created_at
        FROM mentions m
        LEFT JOIN users mu ON mu.id = m.mentioned_user_id
        LEFT JOIN users au ON au.id = m.author_id
        WHERE m.repository_id = {_REPO} OR m.workspace_id = {_WS}
    """,
}


def upgrade() -> None:
    # Self-heal: the kb.spec_sections view selects s.level (added by 0068). On DBs where 0068's
    # column-add didn't take (lineage divergence — observed on qa), the view creation below fails
    # with "column s.level does not exist". Ensure the column exists first, matching the model
    # (Integer NOT NULL DEFAULT 2). Idempotent — a no-op where the column is already present.
    op.execute("ALTER TABLE spec_sections ADD COLUMN IF NOT EXISTS level integer NOT NULL DEFAULT 2;")

    op.execute("CREATE SCHEMA IF NOT EXISTS kb;")
    for name, body in _VIEWS.items():
        op.execute(f"CREATE OR REPLACE VIEW kb.{name} WITH (security_barrier=true) AS {body};")

    # Best-effort read-only role. If the deploy DB user lacks CREATEROLE, skip quietly — kb_query
    # still enforces SELECT-only via its validator and tenant scope via the views above.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kb_readonly') THEN
                CREATE ROLE kb_readonly NOLOGIN;
            END IF;
            GRANT USAGE ON SCHEMA kb TO kb_readonly;
            GRANT SELECT ON ALL TABLES IN SCHEMA kb TO kb_readonly;
            ALTER DEFAULT PRIVILEGES IN SCHEMA kb GRANT SELECT ON TABLES TO kb_readonly;
            EXECUTE format('GRANT kb_readonly TO %I', current_user);
        EXCEPTION WHEN insufficient_privilege OR others THEN
            RAISE NOTICE 'kb_readonly role setup skipped: %', SQLERRM;
        END$$;
        """
    )


def downgrade() -> None:
    for name in _VIEWS:
        op.execute(f"DROP VIEW IF EXISTS kb.{name};")
    op.execute("DROP SCHEMA IF EXISTS kb CASCADE;")
    # Leave the kb_readonly role in place (harmless; may be shared/again-granted).
