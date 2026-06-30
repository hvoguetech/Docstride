"""Document-category resolution and visibility.

A repository sees the union of platform built-ins (workspace_id IS NULL) and its own
workspace's categories. Categories are the flexible external surface; each maps to a
stable internal context_type. Resolution accepts a slug, a display name, or an explicit id.
"""

import re
from typing import Optional
import uuid

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models.document_category import DocumentCategory


def slugify(name: str) -> str:
    """'Product Spec' -> 'product-spec'. Stable, lowercase, hyphenated."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "category"


def visible_query(db: Session, workspace_id: Optional[uuid.UUID]):
    """Categories visible to a repo/workspace: platform built-ins + this workspace's own."""
    q = db.query(DocumentCategory)
    if workspace_id is not None:
        return q.filter(or_(DocumentCategory.workspace_id.is_(None),
                            DocumentCategory.workspace_id == workspace_id))
    return q.filter(DocumentCategory.workspace_id.is_(None))


def list_visible(db: Session, workspace_id: Optional[uuid.UUID]) -> list[DocumentCategory]:
    return (
        visible_query(db, workspace_id)
        .order_by(DocumentCategory.sort_order.asc(), DocumentCategory.name.asc())
        .all()
    )


def resolve(
    db: Session,
    workspace_id: Optional[uuid.UUID],
    *,
    category: Optional[str] = None,
    category_id: Optional[uuid.UUID] = None,
) -> Optional[DocumentCategory]:
    """Resolve a category by explicit id (takes precedence) or by slug/name, scoped to what
    this repo/workspace can see. Returns None when nothing was requested; raises ValueError
    when a requested category isn't found/visible."""
    if category_id is not None:
        cat = visible_query(db, workspace_id).filter(DocumentCategory.id == category_id).first()
        if cat is None:
            raise ValueError("category_id not found or not available in this workspace")
        return cat
    if category:
        wanted = category.strip()
        cat = (
            visible_query(db, workspace_id)
            .filter(or_(DocumentCategory.slug == slugify(wanted),
                        DocumentCategory.slug == wanted,
                        DocumentCategory.name == wanted))
            .first()
        )
        if cat is None:
            raise ValueError(f"Unknown category '{category}'")
        return cat
    return None
