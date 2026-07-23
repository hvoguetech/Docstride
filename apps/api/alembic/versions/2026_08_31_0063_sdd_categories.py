"""Seed SDD format-conformance built-in document categories (atlas #380).

Adds the platform (workspace_id = NULL) categories for the external Spec-Driven-Development
requirement formats atlas can author: Spec Kit (spec/plan/tasks), gstack plan, and EARS PRD.
Their required-section structure lives in code (``document_template.CODE_DEFAULT_TEMPLATES``), so
this migration only seeds the categories so they appear in the picker. Idempotent per slug.

Revision ID: 0063
Revises: 0062
"""

import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None

# (slug, name, default_context_type, sort_order, description) — mirrors BUILTIN_CATEGORIES.
_SEED = [
    ("spec-kit-spec",  "Spec Kit — Spec",  "durable_knowledge", 7,
     "Spec Kit spec.md — requirements, scenarios, acceptance criteria (what & why, no implementation)."),
    ("spec-kit-plan",  "Spec Kit — Plan",  "durable_knowledge", 8,
     "Spec Kit plan.md — the technical plan (architecture, data model, contracts, phases)."),
    ("spec-kit-tasks", "Spec Kit — Tasks", "working_state",      9,
     "Spec Kit tasks.md — the ordered, dependency-aware task breakdown."),
    ("gstack-plan",    "gstack Plan",      "durable_knowledge", 10,
     "gstack plan-review artifact — locked scope, architecture, and the test matrix."),
    ("ears-prd",       "EARS PRD",         "durable_knowledge", 11,
     "PRD with requirements in EARS syntax (Kiro-style)."),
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
    slugs = tuple(s for s, *_ in _SEED)
    op.execute(
        sa.text("DELETE FROM document_categories WHERE workspace_id IS NULL AND slug = ANY(:slugs)")
        .bindparams(sa.bindparam("slugs", value=list(slugs), type_=postgresql.ARRAY(sa.String())))
    )
