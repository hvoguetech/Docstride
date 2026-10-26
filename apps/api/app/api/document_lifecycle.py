"""Document lifecycle API: version labels, custom stages, and the GitHub mirror.

* ``ws_lifecycle_router`` (``/workspaces/{slug}``) — manage the workspace's label set, stage list and
  GitHub mirror (workspace owner/admin, human only).
* ``ws_doc_lifecycle_router`` (``/workspaces/{slug}/documents``) and ``repo_doc_lifecycle_router``
  (``/repos/{owner}/{repo}/documents``) — per document: move/remove a version label, read the version a
  label points to, set the document's stage. Both resolve to the same service calls.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.document import Document
from ..models.document_lifecycle import DocumentStage, DocumentVersionLabel, GitHubDocMirror, VersionLabel
from ..models.user import User
from ..schemas.document import DocumentRevisionResponse
from ..services import document_lifecycle as svc
from .document_categories import _require_human, _require_ws_manager, _ws_or_404

ws_lifecycle_router = APIRouter()
ws_doc_lifecycle_router = APIRouter()
repo_doc_lifecycle_router = APIRouter()


# ── schemas ────────────────────────────────────────────────────────────────────


class LabelIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    color: Optional[str] = Field(None, max_length=16)
    protected: bool = False


class LabelPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    color: Optional[str] = Field(None, max_length=16)
    protected: Optional[bool] = None
    position: Optional[int] = None


class StageIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    phase: str
    color: Optional[str] = Field(None, max_length=16)
    position: Optional[int] = None


class StagePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    color: Optional[str] = Field(None, max_length=16)
    position: Optional[int] = None


class MirrorIn(BaseModel):
    repo_full_name: str = Field(..., pattern=r"^[\w.-]+/[\w.-]+$")
    branch: str = Field("main", min_length=1, max_length=200)
    base_path: str = Field("docs/atlas", min_length=1, max_length=300)
    enabled: bool = True


class MoveLabelIn(BaseModel):
    revision_number: int = Field(..., ge=0)


class SetStageIn(BaseModel):
    stage_key: str


# ── workspace settings: labels ─────────────────────────────────────────────────


def _manager_ws(slug: str, db: Session, user: User):
    _require_human(user)
    ws = _ws_or_404(slug, db)
    _require_ws_manager(ws, user)
    return ws


@ws_lifecycle_router.get("/version-labels")
async def list_version_labels(slug: str, db: Session = Depends(get_db),
                              current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    rows = svc.list_labels(db, ws.id)
    db.commit()
    return [svc.label_dict(r) for r in rows]


@ws_lifecycle_router.post("/version-labels", status_code=status.HTTP_201_CREATED)
async def create_version_label(slug: str, body: LabelIn, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _manager_ws(slug, db, current_user)
    rows = svc.list_labels(db, ws.id)
    key = svc.slug_key(body.name)
    if any(r.key == key for r in rows):
        raise HTTPException(status_code=409, detail=f"A label '{key}' already exists")
    label = VersionLabel(workspace_id=ws.id, key=key, name=body.name.strip(), color=body.color or "#64748B",
                         protected=body.protected, position=len(rows))
    db.add(label)
    db.commit()
    return svc.label_dict(label)


@ws_lifecycle_router.patch("/version-labels/{key}")
async def update_version_label(slug: str, key: str, body: LabelPatch, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _manager_ws(slug, db, current_user)
    svc.list_labels(db, ws.id)
    label = db.query(VersionLabel).filter(VersionLabel.workspace_id == ws.id, VersionLabel.key == key).first()
    if label is None:
        raise HTTPException(status_code=404, detail="Label not found")
    for f, v in body.model_dump(exclude_unset=True).items():
        setattr(label, f, v.strip() if isinstance(v, str) and f == "name" else v)
    db.commit()
    return svc.label_dict(label)


@ws_lifecycle_router.delete("/version-labels/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_version_label(slug: str, key: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _manager_ws(slug, db, current_user)
    label = db.query(VersionLabel).filter(VersionLabel.workspace_id == ws.id, VersionLabel.key == key).first()
    if label is not None:
        db.delete(label)   # cascades its document assignments
        db.commit()


# ── workspace settings: stages ─────────────────────────────────────────────────


@ws_lifecycle_router.get("/document-stages")
async def list_document_stages(slug: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    rows = svc.list_stages(db, ws.id)
    db.commit()
    return [svc.stage_dict(r) for r in rows]


@ws_lifecycle_router.post("/document-stages", status_code=status.HTTP_201_CREATED)
async def create_document_stage(slug: str, body: StageIn, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    ws = _manager_ws(slug, db, current_user)
    rows = svc.list_stages(db, ws.id)
    key = svc.slug_key(body.name)
    if any(r.key == key for r in rows):
        raise HTTPException(status_code=409, detail=f"A stage '{key}' already exists")
    stage = DocumentStage(workspace_id=ws.id, key=key, name=body.name.strip(), phase=svc.validate_phase(body.phase),
                          color=body.color or "#94A3B8",
                          position=body.position if body.position is not None else len(rows))
    db.add(stage)
    db.commit()
    return svc.stage_dict(stage)


@ws_lifecycle_router.patch("/document-stages/{key}")
async def update_document_stage(slug: str, key: str, body: StagePatch, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """Rename / recolor / reorder a stage. Its phase is fixed (it decides what the stage permits) —
    to change it, delete and re-create the stage."""
    ws = _manager_ws(slug, db, current_user)
    svc.list_stages(db, ws.id)
    stage = db.query(DocumentStage).filter(DocumentStage.workspace_id == ws.id, DocumentStage.key == key).first()
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found")
    for f, v in body.model_dump(exclude_unset=True).items():
        setattr(stage, f, v.strip() if isinstance(v, str) and f == "name" else v)
    db.commit()
    return svc.stage_dict(stage)


@ws_lifecycle_router.delete("/document-stages/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document_stage(slug: str, key: str, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """Delete a stage. Each phase must keep at least one stage; documents on the deleted stage fall
    back to the first remaining stage of their phase."""
    ws = _manager_ws(slug, db, current_user)
    rows = svc.list_stages(db, ws.id)
    stage = next((r for r in rows if r.key == key), None)
    if stage is None:
        return
    if sum(1 for r in rows if r.phase == stage.phase) <= 1:
        raise HTTPException(status_code=409, detail=f"The {stage.phase} phase needs at least one stage")
    db.delete(stage)
    db.commit()


# ── workspace settings: GitHub mirror ──────────────────────────────────────────


def _mirror_dict(cfg: Optional[GitHubDocMirror]) -> Optional[dict]:
    if cfg is None:
        return None
    return {"repo_full_name": cfg.repo_full_name, "branch": cfg.branch, "base_path": cfg.base_path,
            "enabled": cfg.enabled}


@ws_lifecycle_router.get("/github-doc-mirror")
async def get_github_doc_mirror(slug: str, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    return _mirror_dict(db.query(GitHubDocMirror).filter(GitHubDocMirror.workspace_id == ws.id).first())


@ws_lifecycle_router.put("/github-doc-mirror")
async def put_github_doc_mirror(slug: str, body: MirrorIn, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """Mirror published documents to a GitHub repo (one-way). Needs the workspace's GitHub App
    installed with Contents: Read & write on that repo."""
    ws = _manager_ws(slug, db, current_user)
    cfg = db.query(GitHubDocMirror).filter(GitHubDocMirror.workspace_id == ws.id).first()
    if cfg is None:
        cfg = GitHubDocMirror(workspace_id=ws.id)
        db.add(cfg)
    cfg.repo_full_name = body.repo_full_name
    cfg.branch = body.branch.strip()
    cfg.base_path = body.base_path.strip().strip("/") or "docs/atlas"
    cfg.enabled = body.enabled
    db.commit()
    return _mirror_dict(cfg)


@ws_lifecycle_router.delete("/github-doc-mirror", status_code=status.HTTP_204_NO_CONTENT)
async def delete_github_doc_mirror(slug: str, db: Session = Depends(get_db),
                                   current_user: User = Depends(get_current_user)):
    ws = _manager_ws(slug, db, current_user)
    db.query(GitHubDocMirror).filter(GitHubDocMirror.workspace_id == ws.id).delete()
    db.commit()


# ── per-document: labels + stage (workspace + repo routes) ─────────────────────


def _ws_doc(slug: str, doc_id: str, db: Session, user: User, *, edit: bool) -> Document:
    from .workspace_scoped import _ws_doc_or_403
    _ws, doc = _ws_doc_or_403(slug, doc_id, db, user, need_edit=edit)
    return doc


def _repo_doc(owner: str, repo: str, doc_id: str, db: Session, user: User, *, edit: bool) -> Document:
    from ..core import doc_access
    from .documents import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, user)
    doc = db.query(Document).filter(Document.id == doc_id, Document.repository_id == repository.id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    (doc_access.ensure_doc_write if edit else doc_access.ensure_doc_read)(db, repository, doc, user)
    return doc


def _at_label(db: Session, doc: Document, key: str) -> DocumentRevisionResponse:
    return DocumentRevisionResponse.model_validate(svc.revision_at_label(db, doc, key))


@ws_doc_lifecycle_router.put("/{doc_id}/labels/{key}")
async def ws_move_label(slug: str, doc_id: str, key: str, body: MoveLabelIn, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user_or_api_key)):
    return svc.move_label(db, _ws_doc(slug, doc_id, db, current_user, edit=True), key, body.revision_number, current_user)


@ws_doc_lifecycle_router.delete("/{doc_id}/labels/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def ws_remove_label(slug: str, doc_id: str, key: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)):
    svc.remove_label(db, _ws_doc(slug, doc_id, db, current_user, edit=True), key, current_user)


@ws_doc_lifecycle_router.get("/{doc_id}/at/{key}", response_model=DocumentRevisionResponse)
async def ws_revision_at_label(slug: str, doc_id: str, key: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user_or_api_key)):
    return _at_label(db, _ws_doc(slug, doc_id, db, current_user, edit=False), key)


@ws_doc_lifecycle_router.put("/{doc_id}/stage")
async def ws_set_stage(slug: str, doc_id: str, body: SetStageIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    return svc.set_stage(db, _ws_doc(slug, doc_id, db, current_user, edit=True), body.stage_key, current_user)


@repo_doc_lifecycle_router.put("/{doc_id}/labels/{key}")
async def repo_move_label(owner: str, repo: str, doc_id: str, key: str, body: MoveLabelIn,
                          db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    return svc.move_label(db, _repo_doc(owner, repo, doc_id, db, current_user, edit=True), key,
                          body.revision_number, current_user)


@repo_doc_lifecycle_router.delete("/{doc_id}/labels/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def repo_remove_label(owner: str, repo: str, doc_id: str, key: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user_or_api_key)):
    svc.remove_label(db, _repo_doc(owner, repo, doc_id, db, current_user, edit=True), key, current_user)


@repo_doc_lifecycle_router.get("/{doc_id}/at/{key}", response_model=DocumentRevisionResponse)
async def repo_revision_at_label(owner: str, repo: str, doc_id: str, key: str, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user_or_api_key)):
    return _at_label(db, _repo_doc(owner, repo, doc_id, db, current_user, edit=False), key)


@repo_doc_lifecycle_router.put("/{doc_id}/stage")
async def repo_set_stage(owner: str, repo: str, doc_id: str, body: SetStageIn, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    return svc.set_stage(db, _repo_doc(owner, repo, doc_id, db, current_user, edit=True), body.stage_key, current_user)
