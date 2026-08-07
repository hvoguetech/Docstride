"""Seed the "Architecture Decision Record" (adr) built-in document category.

Adds the platform (workspace_id = NULL) ADR category so it appears in the type picker and
resolves for create/promote. Its required-section structure lives in code
(``document_template.CODE_DEFAULT_TEMPLATES['adr']``). Idempotent per slug; additive.

Revision ID: 0090
Revises: 0089
"""

import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None

_SEED = [
    ("adr", "Architecture Decision Record", "decision", 12,
     "A single architecture decision (Nygard/MADR): status, context, decision, consequences. "
     "Append-only — superseded, not edited. Standalone or an addendum to a spec."),
]


def upgrade() -> None:
    ctype = postgresql.ENUM(
        "durable_knowledge", "decision", "working_state", "transcript",
        name="context_type", create_type=False,
    )
    cats = sa.table(
        "document_categories",
        sa.column("id", sa.UUID()),
        sa.column("workspace_id", sa.UUID()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("default_context_type", ctype),
        sa.column("sort_order", sa.Integer()),
        sa.column("is_builtin", sa.Boolean()),
    )
    bind = op.get_bind()
    for slug, name, dctype, order, desc in _SEED:
        exists = bind.execute(
            sa.text("SELECT 1 FROM document_categories WHERE workspace_id IS NULL AND slug = :s"),
            {"s": slug},
        ).first()
        if not exists:
            op.bulk_insert(cats, [{
                "id": uuid.uuid4(), "workspace_id": None, "slug": slug, "name": name,
                "description": desc, "default_context_type": dctype,
                "sort_order": order, "is_builtin": True,
            }])


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM document_categories WHERE workspace_id IS NULL AND slug = 'adr'"))
