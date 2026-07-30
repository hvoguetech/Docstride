"""Spec Studio — dashboard entry point that turns an idea or a file into a spec + a run.

The trigger the orchestrator was missing on the dashboard side. Two intents, each routed to the
"relevant" RunEngine and dispatched through the port (payload = run_id only):

- ``POST /studio/specs/generate`` — a free-text prompt → a new (empty) spec Document + a streamed
  ``spec_writer`` run that drafts the spec into it.
- ``POST /studio/specs/upload`` — an uploaded file → a parsed spec Document + a streamed
  ``spec_planner`` run that decomposes it into an epic + INVEST stories (propose-only).

Both return ``{run_id, stream_url, document_id, spec_url}`` so the dashboard chat can watch the
run live at ``GET /api/v1/runs/{run_id}/stream`` and link through to the spec.

Reuse over duplication: document creation/import goes through the existing documents endpoints
(revisioning, chunking, spec extraction all intact); this module only adds the run launch.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.document import Document
from ..models.user import User
from ..schemas.document import DocumentCreate
from ..services import spec_writer  # noqa: F401 — registers SpecWriterEngine on the port
from .documents import create_document, get_repository_or_404, import_document

router = APIRouter()


class GenerateSpecRequest(BaseModel):
    owner: str
    repo: str
    prompt: str
    title: str | None = None
    # Document category slug (the "kind of spec"). Drives which structure template spec_writer
    # drafts against (document_template.resolve_sections keys off the doc's category). Defaults to
    # the product-spec template when omitted.
    category: str | None = None
    # Existing documents (ids) to reference: their content is fed to spec_writer as context AND the
    # new spec is linked to them (document_references backlink graph).
    reference_document_ids: list[str] | None = None


class BuildRequest(BaseModel):
    owner: str
    repo: str
    prompt: str = ""
    document_id: str | None = None      # the spec to build from (living spec, interactive route)
    # Optional mode hint: "interactive"/"preview" (Freestyle live preview) or "autonomous"/"task"
    # (E2B). Omit to let the router decide (default → interactive, falling back to autonomous when
    # the preview route isn't configured).
    mode: str | None = None


def _link_reference_docs(db: Session, repository, document, ref_ids, *, allowed_repo_ids=None) -> list[str]:
    """Validate the referenced docs the user may attach, wire the SAME-repo ones into the
    document_references backlink graph (idempotently), and return every valid (accessible) id to hand
    spec_writer as context. When ``allowed_repo_ids`` is given, a reference may live in ANY repo the
    user can access (not just this one) — cross-project refs are context-only (no cross-repo graph
    edges); without it, refs are confined to this repo."""
    if not ref_ids:
        return []
    from ..models.reference import document_reference_table
    valid: list[str] = []
    for rid in ref_ids:
        ref = db.query(Document).filter(Document.id == rid).first()
        if ref is None or str(ref.id) == str(document.id):
            continue
        # Access check: same repo, or any repo the caller is allowed to reference.
        if allowed_repo_ids is not None:
            if ref.repository_id not in allowed_repo_ids:
                continue
        elif ref.repository_id != repository.id:
            continue
        valid.append(str(ref.id))
        if ref.repository_id == repository.id:  # only wire the intra-repo backlink graph
            exists = db.execute(
                document_reference_table.select().where(
                    (document_reference_table.c.document_id == document.id)
                    & (document_reference_table.c.referenced_document_id == ref.id)
                )
            ).first()
            if not exists:
                db.execute(document_reference_table.insert().values(
                    document_id=document.id, referenced_document_id=ref.id))
    if valid:
        db.commit()
    return valid


def _derive_title(prompt: str) -> str:
    """A short doc title from the prompt's first line (spec writer sets the real H1)."""
    first = (prompt or "").strip().splitlines()[0] if (prompt or "").strip() else ""
    first = first.lstrip("# ").strip()
    return (first[:80] or "Untitled spec")


def _launch(db: Session, *, repository, document: Document, current_user: User,
            owner: str, repo: str, runtime: str, agent_name: str, engine_input: dict) -> dict:
    """Open a background run bound to (repo, doc) and dispatch it by id through the port."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name=agent_name,
        model=settings.SPEC_EXTRACTION_MODEL,
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=None,
        runtime=runtime,
        engine_input=engine_input,
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {
        "run_id": str(run.id),
        "status": run.status,
        "stream_url": f"/api/v1/runs/{run.id}/stream",
        "document_id": str(document.id),
        "spec_url": f"/{owner}/{repo}/docs/{document.id}",
    }


@router.post("/specs/generate")
async def generate_spec(
    body: GenerateSpecRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Prompt → a new spec doc + a streamed ``spec_writer`` run that drafts it."""
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    doc = await create_document(
        body.owner, body.repo,
        DocumentCreate(title=body.title or _derive_title(body.prompt),
                       content_text="", category=(body.category or "product-spec"),
                       summary="Drafting from a prompt…"),
        db, current_user,
    )
    document = db.query(Document).filter(Document.id == doc.id).first()
    from ..core.access import listable_repo_ids_for_user
    ref_ids = _link_reference_docs(db, repository, document, body.reference_document_ids,
                                   allowed_repo_ids=listable_repo_ids_for_user(db, current_user))
    return _launch(
        db, repository=repository, document=document, current_user=current_user,
        owner=body.owner, repo=body.repo, runtime="spec_writer", agent_name="spec-writer",
        engine_input={"document_id": str(document.id), "prompt": body.prompt,
                      "reference_document_ids": ref_ids,
                      "model": settings.SPEC_EXTRACTION_MODEL},
    )


# ── workspace-level specs (no project) — atlas #401 Phase 2 ─────────────────────

class GenerateWorkspaceSpecRequest(BaseModel):
    prompt: str
    title: str | None = None
    category: str | None = None
    # Optional repo to SCAN for grounding (atlas #501) — attached to the spec WITHOUT creating a
    # project. Cloned + read-only by the spec-writer VM. Pass the GitHub repo the picker returned.
    scan_github_owner: str | None = None
    scan_github_repo: str | None = None
    scan_github_url: str | None = None
    scan_github_branch: str | None = None


def _create_workspace_spec_doc(db: Session, workspace, title: str, category_slug: str,
                               current_user: User) -> Document:
    """A spec Document born at WORKSPACE scope (repository_id NULL). ``create_document`` can't do
    this (it force-sets repository_id), so build the doc + its first empty revision directly."""
    from ..models.document import DocumentRevision
    from ..services import document_categories
    try:
        cat = document_categories.resolve(db, workspace.id, category=category_slug)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Unknown document category '{category_slug}'")
    if cat is None:
        raise HTTPException(status_code=422, detail="A document category is required")
    doc = Document(
        repository_id=None, workspace_id=workspace.id, folder_id=None,
        title=title, author_id=current_user.id, category_id=cat.id,
        context_type=cat.default_context_type, readiness="draft",
    )
    db.add(doc)
    db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=current_user.id, title=title,
        content_json={"type": "doc", "content": []}, content_html="<p></p>", content_text="",
        summary="Drafting from a prompt…",
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


def _launch_workspace(db: Session, *, workspace, document: Document, current_user: User,
                      engine_input: dict) -> dict:
    """Launch a spec_writer run for a workspace-level (repo-less) spec."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id, agent_name="spec-writer",
        model=settings.SPEC_EXTRACTION_MODEL, repository_id=None,
        workspace_id=workspace.id, issue_id=None, runtime="spec_writer",
        engine_input=engine_input, status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {
        "run_id": str(run.id),
        "status": run.status,
        "stream_url": f"/api/v1/runs/{run.id}/stream",
        "document_id": str(document.id),
        "spec_url": f"/workspaces/{workspace.slug}/docs/{document.id}",  # read-only workspace doc-view (#401 Phase 2b)
    }


@router.post("/workspaces/{slug}/specs/generate")
async def generate_workspace_spec(
    slug: str,
    body: GenerateWorkspaceSpecRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Prompt → a WORKSPACE-LEVEL spec doc (no project) + a streamed spec_writer run (atlas #401
    Phase 2). Born repo-less (repository_id NULL, workspace_id set); creds resolve at the workspace."""
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles

    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.owner_id != current_user.id and not get_user_roles(current_user.username, ws.slug):
        raise HTTPException(status_code=403, detail="Not a member of this workspace")
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=400, detail="prompt is required")
    document = _create_workspace_spec_doc(
        db, ws, body.title or _derive_title(body.prompt), body.category or "product-spec", current_user)
    # Attach a scan repo (atlas #501) so this project-less spec still grounds in a real codebase.
    if (body.scan_github_url or "").strip():
        document.scan_github_url = body.scan_github_url.strip()
        document.scan_github_owner = (body.scan_github_owner or "").strip() or None
        document.scan_github_repo = (body.scan_github_repo or "").strip() or None
        document.scan_github_branch = (body.scan_github_branch or "").strip() or None
        db.commit()
    return _launch_workspace(
        db, workspace=ws, document=document, current_user=current_user,
        engine_input={"document_id": str(document.id), "prompt": body.prompt,
                      "reference_document_ids": [], "model": settings.SPEC_EXTRACTION_MODEL},
    )


class ScanRepoRequest(BaseModel):
    """Attach (or, when github_url is blank, clear) the repo a project-less spec scans (atlas #501)."""
    scan_github_owner: str | None = None
    scan_github_repo: str | None = None
    scan_github_url: str | None = None
    scan_github_branch: str | None = None


def _authorize_workspace_doc(db: Session, document: Document, current_user: User):
    """A workspace-level doc's author or a member of its workspace may manage its scan repo."""
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    if document.author_id == current_user.id:
        return
    ws = db.query(Workspace).filter(Workspace.id == document.workspace_id).first() if document.workspace_id else None
    if ws is None or (ws.owner_id != current_user.id and not get_user_roles(current_user.username, ws.slug)):
        raise HTTPException(status_code=403, detail="Not allowed to manage this spec")


@router.post("/documents/{document_id}/scan-repo")
def set_document_scan_repo(
    document_id: str,
    body: ScanRepoRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Attach a GitHub repo to an existing spec purely for GROUNDING (atlas #501) — no project is
    created. Pass a blank ``scan_github_url`` to detach. Returns the doc's current scan pointer."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _authorize_workspace_doc(db, document, current_user)
    url = (body.scan_github_url or "").strip()
    if url:
        document.scan_github_url = url
        document.scan_github_owner = (body.scan_github_owner or "").strip() or None
        document.scan_github_repo = (body.scan_github_repo or "").strip() or None
        document.scan_github_branch = (body.scan_github_branch or "").strip() or None
    else:  # detach
        document.scan_github_url = None
        document.scan_github_owner = None
        document.scan_github_repo = None
        document.scan_github_branch = None
    db.commit()
    return {
        "document_id": str(document.id),
        "scan_github_url": document.scan_github_url,
        "scan_github_owner": document.scan_github_owner,
        "scan_github_repo": document.scan_github_repo,
        "scan_github_branch": document.scan_github_branch,
    }


class IntentRequest(BaseModel):
    owner: str
    repo: str
    prompt: str
    document_id: str | None = None   # the currently-active spec, if any


def _classify_intent(db: Session, repository, document, prompt: str) -> str:
    """LLM judge: is the message a change to the ACTIVE spec ('refine'), a brand-new spec
    ('generate'), or genuinely ambiguous ('unsure')? Returns 'unsure' when the model is
    unavailable or non-committal — the UI then asks the user which they meant."""
    from ..services import ai_stage_resolver, intent_router

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds.api_key:
        return "unsure"
    # One shared classifier (atlas #495) — the Builder's active-spec menu. `generate` (a separate
    # new spec) is Builder-specific, so we pass our own menu rather than the router's default.
    intents = {
        "refine": "CHANGES, FIXES, or EXTENDS the active spec (adding requirements/sections/scope is refine)",
        "plan": "break the spec into issues/epics/stories (decompose, 'plan issues', 'create tasks')",
        "qa": "asks a QUESTION about the spec or codebase and requests NO change",
        "generate": "describes a SEPARATE, unrelated spec that should not live in the active one",
        "unsure": "genuinely ambiguous",
    }
    ctx = f"Active spec title: {document.title!r}"
    return intent_router.classify(
        (prompt or "")[:1500], model=creds.model, api_key=creds.api_key,
        intents=intents, context=ctx, fallback="unsure",
    )["intent"]


@router.post("/intent")
async def classify_intent(
    body: IntentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Route a composer "send": refine the active spec vs. draft a new one. Trivially 'generate'
    when no spec is active; LLM-judged when one is. The caller then hits generate/refine."""
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=400, detail="empty message")
    document = None
    if body.document_id:
        document = db.query(Document).filter(
            Document.id == body.document_id, Document.repository_id == repository.id,
        ).first()
    if document is None:
        return {"intent": "generate"}
    return {"intent": _classify_intent(db, repository, document, body.prompt),
            "document_id": str(document.id)}


@router.post("/build")
async def build(body: BuildRequest, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user_or_api_key)):
    """One entry, router decides the path: E2B autonomous coding vs Freestyle live-preview build.
    Returns ``{route, run_id, stream_url}`` — the caller watches the run regardless of route."""
    from ..services import execution_router
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    result = execution_router.launch_routed(
        db, repository=repository, prompt=body.prompt, intent=body.mode,
        document_id=body.document_id, agent_user_id=current_user.id,
    )
    result["stream_url"] = f"/api/v1/runs/{result['run_id']}/stream"
    return result


@router.post("/specs/upload")
async def upload_spec(
    owner: str = Form(...),
    repo: str = Form(...),
    file: UploadFile = File(...),
    category: str = Form("product-spec"),  # the human picks the doc TYPE on upload (atlas #372)
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Uploaded file → a parsed doc of the CHOSEN type. A product spec is ALSO decomposed by a streamed
    ``spec_planner`` run; other document types (ADR, architecture, migration plan, …) are imported for
    review — we no longer assume the type is a product spec or plan it into user stories."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    cat = (category or "product-spec").strip() or "product-spec"
    doc = await import_document(
        owner, repo, file=file, folder_id=None, category=cat,
        db=db, current_user=current_user,
    )
    document = db.query(Document).filter(Document.id == doc.id).first()
    # Only product specs auto-decompose into an epic + INVEST stories. Other types are imported and
    # opened for review — no premature planner run against the wrong assumption.
    if cat == "product-spec":
        return _launch(
            db, repository=repository, document=document, current_user=current_user,
            owner=owner, repo=repo, runtime="spec_planner", agent_name="spec-planner",
            engine_input={"document_id": str(document.id), "model": settings.SPEC_EXTRACTION_MODEL},
        )
    return {"document_id": str(document.id),
            "spec_url": f"/{owner}/{repo}/docs/{document.id}", "status": "imported"}
