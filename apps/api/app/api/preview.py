"""Interactive preview API (atlas #259) — spec-driven build + living-spec sync + promote gate.

The interactive/Freestyle route as a spec-driven loop (not vibe-coding that loses the spec):
- ``POST /studio/preview``           — launch a preview build from a spec Document (the brief).
- ``POST /studio/preview/{id}/sync`` — write what got built back onto the spec (living spec).
  Agent-authored drafting → API-key allowed.
- ``POST /studio/preview/{id}/promote`` — the accountability gate: **human-only** commit+push a
  branch / open a PR from the preview. Building in the preview is a draft; promoting is release.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.agent_trace import AgentRun
from ..models.document import Document
from ..models.user import User
from ..core.actors import acts_as_agent
from .documents import get_repository_or_404

router = APIRouter()


def _require_human(u: User) -> None:
    if acts_as_agent(u):
        raise HTTPException(status_code=403, detail="Accountability action: only a human can promote a preview")


def _preview_run_or_404(db: Session, run_id: str) -> AgentRun:
    run = db.query(AgentRun).filter(AgentRun.id == run_id, AgentRun.runtime == "preview").first()
    if run is None:
        raise HTTPException(status_code=404, detail="preview run not found")
    return run


class LaunchPreviewRequest(BaseModel):
    owner: str
    repo: str
    document_id: str | None = None      # the spec to build from (living spec)
    prompt: str | None = None           # or a bare prompt when there's no spec yet


@router.post("")
async def launch_preview_build(body: LaunchPreviewRequest, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user_or_api_key)):
    """Launch an interactive preview build from a spec (or prompt). Returns
    ``{run_id, stream_url}`` — watch it via the run stream; the app comes up at a preview URL."""
    from ..services import preview_provisioning
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    spec_name = None
    if body.document_id:
        doc = db.query(Document).filter(Document.id == body.document_id,
                                        Document.repository_id == repository.id).first()
        if doc is None:
            raise HTTPException(status_code=404, detail="spec document not found")
        spec_name = doc.title
    run = preview_provisioning.launch_preview(
        db, repository=repository, spec_name=spec_name or (body.prompt or "preview")[:40],
        document_id=body.document_id, prompt=body.prompt, agent_user_id=current_user.id)
    return {"run_id": str(run.id), "stream_url": f"/api/v1/runs/{run.id}/stream"}


@router.get("/{run_id}")
async def get_preview(run_id: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """Poll a preview run: its status + the live ``preview_url`` (once provisioned) to embed."""
    run = _preview_run_or_404(db, run_id)
    ei = run.engine_input or {}
    return {
        "run_id": run_id,
        "status": run.status,
        "preview_url": ei.get("preview_url"),
        "document_id": ei.get("document_id"),
        "outcome": run.outcome,
    }


class SyncSpecRequest(BaseModel):
    content: str                        # the spec markdown reflecting what got built
    summary: str = "Synced from the live build"


@router.post("/{run_id}/sync")
async def sync_preview_spec(run_id: str, body: SyncSpecRequest, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user_or_api_key)):
    """Write what was built back onto this preview's spec Document (living spec)."""
    from ..services import spec_sync
    run = _preview_run_or_404(db, run_id)
    doc_id = (run.engine_input or {}).get("document_id")
    if not doc_id:
        raise HTTPException(status_code=400, detail="this preview run has no linked spec to sync")
    document = db.query(Document).filter(Document.id == doc_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="spec document not found")
    rev = spec_sync.sync_spec(db, document, body.content, editor_id=current_user.id, summary=body.summary)
    db.commit()
    return {"document_id": str(document.id), "revision": rev.revision_number}


class PromoteRequest(BaseModel):
    branch: str | None = None
    title: str | None = None


@router.post("/{run_id}/promote")
async def promote_preview(run_id: str, body: PromoteRequest | None = None,
                          db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """The gate: commit+push a branch / open a PR from the preview. Human-only (release action)."""
    _require_human(current_user)
    from ..services import freestyle_client
    run = _preview_run_or_404(db, run_id)
    # PreviewEngine persisted the env handle onto engine_input after provisioning.
    env_id = (run.engine_input or {}).get("freestyle_env_id")
    if not env_id:
        raise HTTPException(status_code=400, detail="no live preview env to promote (not provisioned?)")
    branch = (body.branch if body else None) or f"preview/{run_id[:8]}"
    result = freestyle_client.promote(env_id, branch=branch,
                                      message=(body.title if body else None) or "Promote preview")
    if result is None:
        raise HTTPException(status_code=502, detail="promote failed (preview route not configured / env gone)")
    return {"promoted": True, "branch": result["branch"], "pr_url": result.get("pr_url")}
