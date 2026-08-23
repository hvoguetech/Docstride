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

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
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
    # Skills picked in the chat composer to load into the agent's ~/.claude/skills for this run
    # (atlas #634 P2). None/empty → all active workspace skills (the baseline).
    skill_slugs: list[str] | None = None
    # EXTRA repos to scan for grounding (atlas #502), beyond this project's own repo. No project
    # created for them. List of {owner, repo, github_url, branch}.
    scan_repos: list[dict] | None = None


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
        # Access check: same repo, any repo the caller may reference, OR a workspace-sibling doc
        # (e.g. an imported connector item / workspace-level doc). The last is context-only — it
        # grounds the writer but gets no cross-repo backlink edge.
        ws_id = getattr(repository, "workspace_id", None)
        if allowed_repo_ids is not None:
            accessible = ref.repository_id in allowed_repo_ids
        else:
            accessible = ref.repository_id == repository.id
        if not accessible and ws_id is not None and ref.workspace_id == ws_id:
            accessible = True
        if not accessible:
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
    # Extra scan repos (atlas #502) — beyond this project's own repo. No project created for them.
    extra = _clean_scan_repos(body.scan_repos or [])
    if extra:
        document.scan_repos = extra
        db.commit()
    from ..core.access import listable_repo_ids_for_user
    ref_ids = _link_reference_docs(db, repository, document, body.reference_document_ids,
                                   allowed_repo_ids=listable_repo_ids_for_user(db, current_user))
    return _launch(
        db, repository=repository, document=document, current_user=current_user,
        owner=body.owner, repo=body.repo, runtime="spec_writer", agent_name="spec-writer",
        engine_input={"document_id": str(document.id), "prompt": body.prompt,
                      "reference_document_ids": ref_ids,
                      "skill_slugs": body.skill_slugs or None,
                      "model": settings.SPEC_EXTRACTION_MODEL},
    )


# ── workspace-level specs (no project) — atlas #401 Phase 2 ─────────────────────

class GenerateWorkspaceSpecRequest(BaseModel):
    prompt: str
    title: str | None = None
    category: str | None = None
    # Workspace docs the user attached as grounding (e.g. imported Jira/Linear items). Validated to
    # this workspace before use, then resolved into the writer's context.
    reference_document_ids: list[str] | None = None
    # Skills picked in the chat composer (atlas #634 P2). None/empty → all active workspace skills.
    skill_slugs: list[str] | None = None
    # Repos to SCAN for grounding (atlas #502) — attached to the spec WITHOUT creating a project;
    # cloned read-only by the spec-writer VM. List of {owner, repo, github_url, branch}.
    scan_repos: list[dict] | None = None
    # Legacy single-repo fields (atlas #501) — still accepted, folded into scan_repos.
    scan_github_owner: str | None = None
    scan_github_repo: str | None = None
    scan_github_url: str | None = None
    scan_github_branch: str | None = None


def _create_workspace_spec_doc(db: Session, workspace, title: str, category_slug: str,
                               current_user: User) -> Document:
    """A spec Document born at WORKSPACE scope (repository_id NULL). ``create_document`` can't do
    this (it force-sets repository_id), so build the doc + its first empty revision directly."""
    from ..models.document import DocumentRevision
    from ..services import document_categories, spec_folders
    try:
        cat = document_categories.resolve(db, workspace.id, category=category_slug)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Unknown document category '{category_slug}'")
    if cat is None:
        raise HTTPException(status_code=422, detail="A document category is required")
    # File Builder-drafted specs into the workspace's 'Drafts' folder so they're organized from birth
    # (else they pile up at the Documents root). Best-effort — folder-less if it can't be resolved.
    _drafts = spec_folders.ensure_drafts_folder(db, workspace.id, slug=workspace.slug)
    doc = Document(
        repository_id=None, workspace_id=workspace.id, folder_id=(_drafts.id if _drafts else None),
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
    # Attach scan repos (atlas #501/#502) so this project-less spec grounds in real codebases.
    repos = _clean_scan_repos(body.scan_repos or [])
    if not repos and (body.scan_github_url or "").strip():  # legacy single
        repos = _clean_scan_repos([{"owner": body.scan_github_owner, "repo": body.scan_github_repo,
                                    "github_url": body.scan_github_url, "branch": body.scan_github_branch}])
    if repos:
        document.scan_repos = repos
        db.commit()
    # Attached grounding docs — confined to THIS workspace (imported items are workspace-scoped), then
    # resolved into the writer's context alongside any scan repos.
    ref_ids: list[str] = []
    if body.reference_document_ids:
        rows = db.query(Document.id).filter(
            Document.id.in_(body.reference_document_ids[:12]),
            Document.workspace_id == ws.id).all()
        ref_ids = [str(r[0]) for r in rows]
    return _launch_workspace(
        db, workspace=ws, document=document, current_user=current_user,
        engine_input={"document_id": str(document.id), "prompt": body.prompt,
                      "reference_document_ids": ref_ids, "skill_slugs": body.skill_slugs or None,
                      "model": settings.SPEC_EXTRACTION_MODEL},
    )


class GenerateAppRequest(BaseModel):
    prompt: str
    starter: str | None = None          # baked template; defaults to vite-react-supabase (atlas #590)
    document_id: str | None = None      # optional spec to build from (brief); else the prompt is the brief


@router.post("/workspaces/{slug}/generate-app")
async def generate_app(
    slug: str,
    body: GenerateAppRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Prompt → a NEW generated app: scaffold a greenfield Vite+React+Supabase project and boot a live
    preview (atlas #590; pooled dev Supabase injected per #591). Workspace-scoped, no source repo. The
    caller watches the run stream and polls ``GET /studio/preview/{run_id}`` for the ``preview_url`` —
    the run uses ``runtime="preview"`` so that existing poll endpoint works unchanged."""
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    from ..services import preview_provisioning

    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.owner_id != current_user.id and not get_user_roles(current_user.username, ws.slug):
        raise HTTPException(status_code=403, detail="Not a member of this workspace")
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=400, detail="prompt is required")
    if not preview_provisioning.is_generate_enabled():
        raise HTTPException(status_code=503, detail="app generation is not configured (FREESTYLE_SERVICE_URL)")

    starter = (body.starter or "vite-react-supabase").strip() or "vite-react-supabase"
    run = preview_provisioning.launch_generate(
        db, workspace=ws, starter=starter, spec_name=_derive_title(body.prompt),
        prompt=body.prompt, document_id=body.document_id, agent_user_id=current_user.id,
    )
    return {
        "run_id": str(run.id),
        "status": run.status,
        "stream_url": f"/api/v1/runs/{run.id}/stream",
        "preview_poll_url": f"/api/v1/studio/preview/{run.id}",
        "starter": starter,
    }


class ScanRepoItem(BaseModel):
    owner: str | None = None
    repo: str | None = None
    github_url: str
    branch: str | None = None


class ScanReposRequest(BaseModel):
    """Set the FULL list of repos a spec scans for grounding (atlas #502) — the caller owns the list."""
    repos: list[ScanRepoItem] = []


def _authorize_doc(db: Session, document: Document, current_user: User):
    """May the caller manage this spec's scan repos? Its author always; a project-bound doc via the
    project's access check; a workspace-level doc via workspace membership."""
    if document.author_id == current_user.id:
        return
    if document.repository_id:  # project-bound → reuse the repo access check
        from ..models.repository import Repository
        repo = db.query(Repository).filter(Repository.id == document.repository_id).first()
        owner = getattr(getattr(repo, "owner", None), "username", None) if repo else None
        if repo is not None and owner:
            try:
                get_repository_or_404(owner, repo.name, db, current_user)
                return
            except HTTPException:
                pass
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    ws = db.query(Workspace).filter(Workspace.id == document.workspace_id).first() if document.workspace_id else None
    if ws is not None and (ws.owner_id == current_user.id or get_user_roles(current_user.username, ws.slug)):
        return
    raise HTTPException(status_code=403, detail="Not allowed to manage this spec")


def _project_repo_of(db: Session, document: Document) -> dict | None:
    """The owning project's repo, as a base (non-removable) scan source for the UI (atlas #502)."""
    if not document.repository_id:
        return None
    from ..models.repository import Repository
    repo = db.query(Repository).filter(Repository.id == document.repository_id).first()
    if repo is None or not getattr(repo, "github_url", None):
        return None
    return {
        "owner": getattr(getattr(repo, "owner", None), "username", None),
        "repo": repo.name,
        "github_url": repo.github_url,
        "branch": getattr(repo, "github_default_branch", None),
    }


def _clean_scan_repos(items) -> list[dict]:
    out: list[dict] = []
    seen: set = set()
    for r in items or []:
        url = (getattr(r, "github_url", None) or (r.get("github_url") if isinstance(r, dict) else None) or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        get = (lambda k: getattr(r, k, None)) if not isinstance(r, dict) else (lambda k: r.get(k))
        out.append({"owner": (get("owner") or "").strip() or None, "repo": (get("repo") or "").strip() or None,
                    "github_url": url, "branch": (get("branch") or "").strip() or None})
    return out


@router.get("/documents/{document_id}/scan-repos")
def get_document_scan_repos(
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The spec's attached scan repos + its owning project's repo (the base). Atlas #502."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _authorize_doc(db, document, current_user)
    return {"repos": [r for r in (document.scan_repos or []) if isinstance(r, dict)],
            "project_repo": _project_repo_of(db, document)}


@router.put("/documents/{document_id}/scan-repos")
def set_document_scan_repos(
    document_id: str,
    body: ScanReposRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Set the spec's attached scan repos (atlas #502) — grounding sources, NO project created. These
    are EXTRA repos; a project-bound spec also always scans its project's repo. Returns the new list."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _authorize_doc(db, document, current_user)
    document.scan_repos = _clean_scan_repos(body.repos)
    db.commit()
    return {"repos": document.scan_repos, "project_repo": _project_repo_of(db, document)}


class PreviewRequest(BaseModel):
    revision_number: int | None = None   # which spec version to prototype; None → current/live
    instruction: str | None = None       # freeform steer from `/preview <prompt>`


@router.post("/documents/{document_id}/preview")
def generate_document_preview(
    document_id: str,
    body: PreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Generate a self-contained HTML prototype of the spec (a specific revision, else current) via the
    LLM and store it on the doc — rendered in the Builder Preview pane (atlas — /preview). Sync def so
    the blocking LLM call runs off the event loop (like onboard/refine)."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _authorize_doc(db, document, current_user)
    from ..services import spec_preview
    html, rev = spec_preview.generate_html(db, document, revision_number=body.revision_number,
                                           instruction=body.instruction)
    if not html:
        raise HTTPException(status_code=502,
                            detail="Couldn't generate a preview — the spec may be empty or no AI key is configured.")
    # Keep one preview PER version (switchable in the pane) + the latest as the default/back-compat slot.
    key = str(rev) if rev is not None else "0"
    by_rev = dict(getattr(document, "preview_html_by_rev", None) or {})
    by_rev[key] = html
    document.preview_html_by_rev = by_rev
    document.preview_html = html
    document.preview_revision_number = rev
    db.commit()
    return {"html": html, "revision_number": rev}


@router.get("/documents/{document_id}/preview")
def get_document_preview(
    document_id: str,
    revision_number: int | None = Query(None, description="which version's preview to return; None → latest"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """A stored HTML prototype for this spec + the list of versions that have one. ``revision_number``
    picks a version; None → the latest generated. Empty until /preview is run."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _authorize_doc(db, document, current_user)
    by_rev = getattr(document, "preview_html_by_rev", None) or {}
    versions = sorted(int(k) for k in by_rev.keys() if str(k).isdigit())
    latest = getattr(document, "preview_revision_number", None)
    sel = revision_number if revision_number is not None else latest
    html = None
    sel_rev = None
    if sel is not None and str(sel) in by_rev:
        html, sel_rev = by_rev[str(sel)], sel
    elif latest is not None and str(latest) in by_rev:
        html, sel_rev = by_rev[str(latest)], latest
    else:  # back-compat: a preview generated before per-version storage
        html, sel_rev = getattr(document, "preview_html", None), latest
    return {"html": html, "revision_number": sel_rev,
            "versions": versions, "latest_revision_number": latest}


class IntentRequest(BaseModel):
    owner: str
    repo: str
    prompt: str
    document_id: str | None = None   # the currently-active spec, if any
    # Recent conversation turns ([{role, content}], oldest→newest) so routing considers the whole
    # thread, not just the last line — e.g. after outlining a spec, "finalize and create it" is a
    # refine of THIS spec, not a new one.
    conversation: list[dict] | None = None


def _classify_intent(db: Session, repository, document, prompt: str, conversation=None) -> str:
    """LLM judge: is the message a change to the ACTIVE spec ('refine'), a brand-new spec
    ('generate'), or genuinely ambiguous ('unsure')? Returns 'unsure' when the model is
    unavailable or non-committal — the UI then asks the user which they meant.

    ``conversation`` (recent [{role, content}] turns) is folded into the judge's context so a
    follow-up that only makes sense against the thread — e.g. "finalize and create it" after
    outlining a spec — routes correctly instead of reading as ambiguous."""
    from ..services import ai_stage_resolver, intent_router

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds.api_key:
        return "unsure"
    # One shared classifier (atlas #495) — the Builder's active-spec menu. `generate` (a separate
    # new spec) is Builder-specific, so we pass our own menu rather than the router's default.
    intents = {
        "refine": "CHANGES, FIXES, EXTENDS, COMPLETES, or FINALIZES the active spec — including "
                  "'finalize', 'create it', 'make the spec', 'go ahead' when they refer to the spec/"
                  "outline being discussed (adding requirements/sections/scope is refine)",
        "plan": "break the spec into issues/epics/stories (decompose, 'plan issues', 'create tasks')",
        "build": "asks to IMPLEMENT / EXECUTE / BUILD the spec into working code — 'build it', "
                 "'generate the code', 'implement this', 'write the code', 'ship it', 'run the agent' "
                 "(execution, NOT editing the spec text)",
        "qa": "asks a QUESTION about the spec or codebase and requests NO change",
        "generate": "describes a SEPARATE, unrelated NEW spec that should NOT live in the active one",
        "unsure": "genuinely ambiguous even given the conversation",
    }
    ctx = f"Active spec title: {document.title!r}"
    if conversation:
        # Last few turns, oldest→newest, so the judge routes on the whole thread. Bounded so a long
        # session can't blow the classifier prompt.
        lines = [
            f"{(m.get('role') or 'user')}: {str(m.get('content') or '')[:500]}"
            for m in conversation[-8:]
            if isinstance(m, dict) and str(m.get('content') or '').strip()
        ]
        if lines:
            ctx += "\n\nRecent conversation (oldest→newest):\n" + "\n".join(lines)
    return intent_router.classify(
        (prompt or "")[:1500], model=creds.model, api_key=creds.api_key,
        intents=intents, context=ctx[:4000], fallback="unsure",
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
    return {"intent": _classify_intent(db, repository, document, body.prompt, body.conversation),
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
