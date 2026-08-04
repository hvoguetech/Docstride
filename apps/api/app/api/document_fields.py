"""Custom document metadata FIELD definitions (DMS governance).

Workspace-scoped CRUD for the metadata field schema. Values are set per-document via
POST /repos/{owner}/{repo}/documents/{id}/properties (in documents.py).
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.document_field_definition import DocumentFieldDefinition, FIELD_TYPES
from ..schemas.document import DocumentFieldDefinitionCreate, DocumentFieldDefinitionResponse
from .workspace_scoped import get_workspace_or_404

router = APIRouter()


@router.get("/workspaces/{slug}/document-fields", response_model=list[DocumentFieldDefinitionResponse])
async def list_document_fields(
    slug: str,
    category: Optional[str] = Query(None, description="Only fields for this doc type + the global ones"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The workspace's custom metadata fields. When ``category`` is given, returns fields scoped to
    that type PLUS the workspace-wide ones (category_slug IS NULL)."""
    workspace = get_workspace_or_404(slug, db, current_user)
    q = db.query(DocumentFieldDefinition).filter(DocumentFieldDefinition.workspace_id == workspace.id)
    if category:
        q = q.filter(or_(DocumentFieldDefinition.category_slug == category,
                         DocumentFieldDefinition.category_slug.is_(None)))
    return q.order_by(DocumentFieldDefinition.sort_order, DocumentFieldDefinition.label).all()


@router.post("/workspaces/{slug}/document-fields", response_model=DocumentFieldDefinitionResponse,
             status_code=status.HTTP_201_CREATED)
async def create_document_field(
    slug: str,
    data: DocumentFieldDefinitionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Define a custom metadata field. `select` fields should carry ``options``."""
    workspace = get_workspace_or_404(slug, db, current_user)
    if data.field_type not in FIELD_TYPES:
        raise HTTPException(status_code=422, detail=f"field_type must be one of {FIELD_TYPES}")
    key = data.key.strip()
    if not key:
        raise HTTPException(status_code=422, detail="key is required")
    dup = db.query(DocumentFieldDefinition).filter(
        DocumentFieldDefinition.workspace_id == workspace.id,
        DocumentFieldDefinition.category_slug == data.category_slug,
        DocumentFieldDefinition.key == key,
    ).first()
    if dup:
        raise HTTPException(status_code=409, detail="A field with this key already exists for this scope")
    field = DocumentFieldDefinition(
        workspace_id=workspace.id,
        category_slug=data.category_slug,
        key=key,
        label=data.label.strip(),
        field_type=data.field_type,
        options=(data.options or None),
        required=bool(data.required),
        sort_order=data.sort_order,
    )
    db.add(field)
    db.commit()
    db.refresh(field)
    return field


@router.delete("/workspaces/{slug}/document-fields/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document_field(
    slug: str,
    field_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a field definition. Existing values on documents are left untouched (orphaned keys are
    simply not rendered)."""
    workspace = get_workspace_or_404(slug, db, current_user)
    field = db.query(DocumentFieldDefinition).filter(
        DocumentFieldDefinition.id == field_id,
        DocumentFieldDefinition.workspace_id == workspace.id,
    ).first()
    if not field:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Field not found")
    db.delete(field)
    db.commit()
    return None
