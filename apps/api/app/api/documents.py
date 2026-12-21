"""Document API routes."""

import asyncio
import json
import logging
import secrets
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Form, Request
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..core.config import settings
from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..core import doc_access
from ..models.document_share import DocumentShare, SHARE_ROLES
from ..models.document_share_link import DocumentShareLink
from ..models.session_message import SessionMessage, SESSION_MESSAGE_ROLES
from ..models.spec_review_finding import SpecReviewFinding
from ..middleware.auth import get_current_user, get_current_user_or_api_key, get_current_user_optional
from ..core.security import verify_token, create_collab_token
from starlette.responses import StreamingResponse
from ..services import run_stream
from ..services import doc_presence
from ..services import doc_lock_requests
from ..services import activity_log
from ..services import mentions
from ..services import attachments
from ..services.comment_threads import apply_resolved
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, DocumentRevision, DocumentLockLog, Folder, DocumentReview, DocumentComment, DocumentCommentReaction, DocumentSuggestion, SpecSection, AcceptanceCriterion, ACStatus, ContextType, ContextStatus, ReviewStatus, SpecReadiness, SPEC_READINESS_TRANSITIONS, DocumentVerification, DocumentSignoff, SpecQuestion, next_ac_ref
from ..services import context_taxonomy
from ..services import document_categories
from ..schemas.document import (
    DocumentCreate,
    DocumentUpdate,
    DocumentPropertiesUpdate,
    LegalHoldRequest,
    RetentionRequest,
    SignoffRequestInput,
    SignoffDecisionInput,
    DocumentSignoffResponse,
    DocumentResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentSupersedeRequest,
    DocumentDeprecateRequest,
    DocumentScopeRequest,
    DocumentTransferRequest,
    DocumentRevisionCreate,
    DocumentRevisionResponse,
    DocumentRevisionSummaryResponse,
    DocumentRevertRequest,
    DocumentLockRequest,
    DocumentUnlockRequest,
    DocumentReviewCreate,
    DocumentReviewResponse,
    DocumentCommentCreate,
    DocumentReviewBatchSubmit,
    DocumentSuggestionCreate,
    RequestReviewInput,
    SpecSectionCreate,
    ADRSectionCreate,
    SpecSectionUpdate,
    AcceptanceCriterionCreate,
    AcceptanceCriterionUpdate,
    AcceptanceCriterionSetStatus,
    AcceptanceCriterionLinkIssue,
    ACAttributionApply,
    AcceptanceCriterionResponse,
    TestCaseSpecResponse,
    TestCaseSpecStatusUpdate,
    DocumentVerificationResponse,
)
from ..models.test_case_spec import TestCaseSpec
from ..models.issue import Issue
from ..models.reference import issue_document_table
from ..models.linked_pr import LinkedPullRequest
from ..models.file import FileAsset, FileVersion
from ..models.workspace import Workspace
from ..services.event_bus import event_bus
from ..services import chunking
from ..services import spec_scoring
from ..schemas.spec_quality_score import SpecQualityScoreResponse, SpecQualityReport
from ..schemas.spec_advisor import SpecAdvisorReport
from ..rbac.enforcer import get_user_roles
from ..core.actors import acts_as_agent
from pydantic import BaseModel, Field

router = APIRouter()

logger = logging.getLogger(__name__)


def _schedule_spec_extraction(document_id) -> None:
    """Kick off the spec-extraction agent (c6g.7 / plan §9) non-blocking, so the
    create/revision request returns immediately. Best-effort: no-ops when there is
    no running loop or extraction is disabled (the service guards on the API key)."""
    from ..services.spec_extraction import run_extraction_for_document
    try:
        asyncio.create_task(asyncio.to_thread(run_extraction_for_document, str(document_id)))
    except RuntimeError:
        logger.debug("no running loop; skipping background spec extraction")


def _schedule_spec_scoring(document_id) -> None:
    """Kick off advisory spec attribute scoring non-blocking (docs/spec-attribute-scoring-plan.md).
    Best-effort: no-ops when there is no running loop or scoring is disabled."""
    from ..services.spec_scoring import run_scoring_for_document
    try:
        asyncio.create_task(asyncio.to_thread(run_scoring_for_document, str(document_id)))
    except RuntimeError:
        logger.debug("no running loop; skipping background spec scoring")


def _schedule_spec_structure(document_id) -> None:
    """Kick off advisory spec STRUCTURE analysis (required-element coverage for the spec's
    type) non-blocking. Best-effort; no-ops when disabled / no running loop."""
    from ..services.spec_structure import run_for_document
    try:
        asyncio.create_task(asyncio.to_thread(run_for_document, str(document_id)))
    except RuntimeError:
        logger.debug("no running loop; skipping background spec structure analysis")


def _schedule_doc_embedding(document_id) -> None:
    """Compute pgvector embeddings for the doc's retrieval chunks (atlas #263 Phase 3) off the
    request path — so hybrid (semantic) retrieval improves without slowing the write. Best-effort:
    no-ops when there's no running loop or no embed key (chunks stay lexical-only)."""
    from ..services.chunking import run_embed_for_document
    try:
        asyncio.create_task(asyncio.to_thread(run_embed_for_document, str(document_id)))
    except RuntimeError:
        logger.debug("no running loop; skipping background document embedding")


def _schedule_onyx_index(document_id) -> None:
    """Index this document into its workspace's Onyx project (one project per workspace),
    off the request path. Best-effort/fail-open: no broker or Onyx disabled → no-op."""
    if not settings.ONYX_AUTO_INDEX_DOCS:
        return

    def _enqueue() -> None:
        try:
            from ..tasks.onyx_tasks import onyx_index_document
            onyx_index_document.delay(str(document_id))
        except Exception:
            logger.debug("could not enqueue onyx index for document %s", document_id, exc_info=True)

    # Publishing to the broker can block for many seconds while Celery retries an unreachable
    # Redis (e.g. local dev without Redis), so enqueue from a worker thread instead of the request.
    try:
        asyncio.get_running_loop().run_in_executor(None, _enqueue)
    except RuntimeError:
        _enqueue()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


def get_repo_for_reviewer(owner: str, repo: str, doc_id: str, db: Session, current_user: User) -> Repository:
    """Like get_repository_or_404, but also allows a user who is a reviewer on this document
    (so reviewers who are not the repo owner can read/act during the review workflow)."""
    repository = db.query(Repository) \
        .join(User, Repository.owner_id == User.id) \
        .filter(User.username == owner, Repository.name == repo) \
        .first()
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    # Owner OR workspace member (same rule as every other endpoint).
    try:
        ensure_repo_access(repository, current_user, db)
        return repository
    except HTTPException:
        pass
    # Otherwise allow a reviewer on this specific document (review workflow).
    is_reviewer = db.query(DocumentReview).filter(
        DocumentReview.document_id == doc_id,
        DocumentReview.reviewer_id == current_user.id,
    ).first()
    if is_reviewer:
        return repository
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


# ── Document CRUD ──────────────────────────────────────────────────────────


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    owner: str,
    repo: str,
    folderId: Optional[str] = Query(None, description="Filter by folder id"),
    q: Optional[str] = Query(None, description="Search documents by title or content"),
    type: Optional[str] = Query(None, description="Filter by context_type: durable_knowledge|decision|working_state|transcript"),
    category: Optional[str] = Query(None, description="Filter by category slug or name"),
    is_template: Optional[bool] = Query(None, description="Filter to (or exclude) template documents"),
    include_archived: bool = Query(False, description="Include superseded/deprecated documents"),
    include_workspace: bool = Query(False, description="Also list the workspace's documents the caller can see"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # agents may read linked docs (repo-access still enforced)
):
    """List documents in a repository, optionally filtered by folder, search, or context type.

    By default only active documents are returned — superseded and deprecated units are
    excluded unless include_archived=true. ``include_workspace`` adds the repository's workspace
    documents (``repository_id`` null) the caller may see — what the MCP ``list_documents`` uses."""
    import uuid
    from sqlalchemy import and_, or_, false as sa_false
    repository = _repo_only_or_404(owner, repo, db)

    # Access: members see all; a non-member is scoped to docs shared with them (#259). A
    # non-member with no shares gets 403 (unchanged behavior for true outsiders).
    repo_clause = Document.repository_id == repository.id
    try:
        ensure_repo_access(repository, current_user, db)
    except HTTPException:
        shared_ids = doc_access.shared_doc_ids_in_repo(db, repository, current_user)
        if not shared_ids and not include_workspace:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        repo_clause = and_(repo_clause, Document.id.in_(shared_ids or []))

    clause = repo_clause
    if include_workspace and repository.workspace_id:
        ws_clause = and_(Document.repository_id.is_(None), Document.workspace_id == repository.workspace_id)
        visible = doc_access.visible_workspace_doc_ids(db, repository.workspace_id, current_user)
        if visible is not None:
            ids = []
            for v in visible:
                try:
                    ids.append(uuid.UUID(str(v)))
                except ValueError:
                    pass
            ws_clause = and_(ws_clause, Document.id.in_(ids)) if ids else and_(ws_clause, sa_false())
        clause = or_(repo_clause, ws_clause)
    query = db.query(Document).filter(clause)

    # Context taxonomy filter
    if type is not None:
        try:
            query = query.filter(Document.context_type == context_taxonomy.coerce_type(type))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    # Category filter (slug/name, scoped to what this repo can see)
    if category is not None:
        try:
            cat = document_categories.resolve(db, repository.workspace_id, category=category)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        query = query.filter(Document.category_id == (cat.id if cat else None))

    # Template filter
    if is_template is not None:
        query = query.filter(Document.is_template.is_(is_template))

    # Hide superseded/deprecated units by default
    if not include_archived:
        query = query.filter(Document.context_status == ContextStatus.active)

    # Filter by folder
    if folderId is not None:
        if folderId == "":
            # Root-level documents (no folder)
            query = query.filter(Document.folder_id.is_(None))
        else:
            query = query.filter(Document.folder_id == folderId)

    # Search by title or revision content_text
    if q:
        search_term = f"%{q}%"
        query = query.filter(
            Document.title.ilike(search_term)
            | Document.id.in_(
                db.query(DocumentRevision.document_id)
                .filter(DocumentRevision.content_text.ilike(search_term))
                .distinct()
            )
        )

    documents = query.order_by(Document.updated_at.desc()).all()

    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in documents],
        total=len(documents),
    )


@router.get("/templates")
async def list_spec_templates(
    owner: str,
    repo: str,
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Built-in spec templates (skeletons) offered when creating a document. Defined BEFORE
    the /{doc_id} route so 'templates' isn't captured as a document id.

    When ``category`` is given, a skeleton for that document TYPE (derived from its structure
    template — repo → workspace → platform → code) is prepended, so a new doc of that type is
    scaffolded with the right sections (atlas #372)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    from ..services import spec_templates, document_template
    result = list(spec_templates.list_templates())
    if category:
        slug_used, sections = document_template.resolve_sections(db, category, repository)
        body = "# {title}\n\n" + "\n\n".join(
            f"## {s['title']}" + (f"\n_{s['hint']}_" if s.get("hint") else "") for s in sections
        ) + "\n"
        result.insert(0, {
            "key": f"category:{slug_used}",
            "name": f"{slug_used.replace('-', ' ').title()} structure",
            "description": "Recommended structure for this document type.",
            "content": body,
        })
    return result


@router.get("/specs-overview")
async def specs_overview(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec-scoped board/table data: one row per active document with the governed fields
    we already compute — readiness, AC coverage (met/total), quality aggregate, lock/claim,
    updated_at. Defined before /{doc_id} so 'specs-overview' isn't read as a document id."""
    from ..models.spec_quality_score import SpecQualityScore

    repository = get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .filter(Document.repository_id == repository.id,
                Document.context_status == ContextStatus.active)
        .order_by(Document.updated_at.desc())
        .all()
    )
    if not docs:
        return []
    doc_ids = [d.id for d in docs]

    # AC coverage per document (met/waived vs total), via section→AC join.
    ac_total: dict = {}
    ac_met: dict = {}
    rows = (
        db.query(SpecSection.document_id, AcceptanceCriterion.status)
        .join(AcceptanceCriterion, AcceptanceCriterion.section_id == SpecSection.id)
        .filter(SpecSection.document_id.in_(doc_ids))
        .all()
    )
    for did, st in rows:
        ac_total[did] = ac_total.get(did, 0) + 1
        if st in (ACStatus.met, ACStatus.waived):
            ac_met[did] = ac_met.get(did, 0) + 1

    # Requirements coverage (% of clauses met with their implementing work merged) per doc.
    from ..services import requirements_coverage
    pct_done = requirements_coverage.pct_done_by_document(db, repository.id, docs)

    # Quality aggregate = mean score of the CURRENT revision's attribute scores.
    cur_rev = {d.id: d.current_revision_id for d in docs}
    q_sum: dict = {}
    q_cnt: dict = {}
    for did, rid, score in (
        db.query(SpecQualityScore.document_id, SpecQualityScore.revision_id, SpecQualityScore.score)
        .filter(SpecQualityScore.document_id.in_(doc_ids))
        .all()
    ):
        if rid == cur_rev.get(did):
            q_sum[did] = q_sum.get(did, 0) + score
            q_cnt[did] = q_cnt.get(did, 0) + 1

    out = []
    for d in docs:
        total = ac_total.get(d.id, 0)
        met = ac_met.get(d.id, 0)
        cnt = q_cnt.get(d.id, 0)
        out.append({
            "id": str(d.id),
            "title": d.title,
            "readiness": d.readiness.value if hasattr(d.readiness, "value") else d.readiness,
            "folder_id": str(d.folder_id) if d.folder_id else None,
            "is_locked": bool(d.is_locked),
            "ac_met": met,
            "ac_total": total,
            "pct_done": pct_done.get(str(d.id)),
            "quality_aggregate": round(q_sum[d.id] / cnt) if cnt else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        })
    return out


@router.get("/linked", response_model=DocumentListResponse)
async def list_project_linked_documents(
    owner: str,
    repo: str,
    include_archived: bool = Query(False, description="Include superseded/deprecated documents"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Docs DERIVED for this project via its issues (docs decoupling #421/#423): every document
    linked to an issue in this repo — through the issue↔document link OR a spec section's
    linked_issue_id. This is the project 'Docs tab' as a filtered view once documents are
    workspace-level and no longer repo-owned. Additive — the default repo docs list (GET "") is
    unchanged until the phase-4 cutover. Defined before /{doc_id} so 'linked' isn't read as an id."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue_ids = [i for (i,) in db.query(Issue.id).filter(Issue.repository_id == repository.id).all()]
    if not issue_ids:
        return DocumentListResponse(documents=[], total=0)

    doc_ids: set = set()
    for row in db.execute(
        issue_document_table.select()
        .with_only_columns(issue_document_table.c.document_id)
        .where(issue_document_table.c.issue_id.in_(issue_ids))
    ).all():
        doc_ids.add(row[0])
    for (did,) in (
        db.query(SpecSection.document_id)
        .filter(SpecSection.linked_issue_id.in_(issue_ids))
        .distinct()
        .all()
    ):
        doc_ids.add(did)
    if not doc_ids:
        return DocumentListResponse(documents=[], total=0)

    query = db.query(Document).filter(Document.id.in_(doc_ids))
    if not include_archived:
        query = query.filter(Document.context_status == ContextStatus.active)
    docs = query.order_by(Document.updated_at.desc()).all()
    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


@router.get("/{doc_id}/coverage-gaps")
async def document_coverage_gaps(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Decomposition coverage gaps (AI-PM Phase 1, atlas #361): REQUIREMENT-bearing spec sections of
    this document with NO implementing issue (``SpecSection.linked_issue_id is null``) — the sections
    that would be silently out of every release's scope. Prose/narrative sections (Goals, Overview,
    Risks, Open questions, …) are excluded: they carry no buildable requirement, so 'no issue' is fine."""
    from ..services.spec_body_parse import is_prose_section

    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    sections = (
        db.query(SpecSection)
        .filter(SpecSection.document_id == document.id)
        .order_by(SpecSection.position)
        .all()
    )
    # A section needs an implementing issue only if it's a requirement section (not prose).
    requirement_sections = [s for s in sections if not is_prose_section(s.title)]
    gaps = [s for s in requirement_sections if s.linked_issue_id is None]

    # Of the sections that HAVE an issue, which are actually scheduled? A section is only
    # "scheduled to ship" if its implementing issue is in some release. An issue detached to
    # the backlog (release_id NULL) leaves its requirement covered-but-unscheduled — planned,
    # yet in no release's scope. Surfacing this is the reverse of the release AC checklist:
    # de-scoping issues can never silently drop a requirement off the radar.
    covered_sections = [s for s in requirement_sections if s.linked_issue_id is not None]
    issue_ids = {s.linked_issue_id for s in covered_sections}
    release_by_issue: dict = {}
    if issue_ids:
        for iid, rel_id in db.query(Issue.id, Issue.release_id).filter(Issue.id.in_(issue_ids)).all():
            release_by_issue[iid] = rel_id
    # None here = issue is in no release, or the link dangles — either way, not scheduled.
    unscheduled = [s for s in covered_sections if release_by_issue.get(s.linked_issue_id) is None]

    return {
        "document_id": str(document.id),
        "sections_total": len(sections),
        "requirement_sections_total": len(requirement_sections),
        "covered_count": len(requirement_sections) - len(gaps),
        "uncovered_count": len(gaps),
        # Of the covered sections: how many are in a release vs. floating in the backlog.
        "scheduled_count": len(covered_sections) - len(unscheduled),
        "unscheduled_count": len(unscheduled),
        "gaps": [
            {"section_id": str(s.id), "title": s.title, "position": s.position, "status": s.status}
            for s in gaps
        ],
        "unscheduled": [
            {"section_id": str(s.id), "title": s.title, "position": s.position, "status": s.status}
            for s in unscheduled
        ],
    }


@router.get("/{doc_id}/structure-lint")
async def document_structure_lint(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Structure conformance of a spec against its document type's template (atlas #372) — powers the
    "Structure ✓ / N issues" readiness badge. Computed ON READ from the current revision, so it
    reflects live human edits. Uses the UNIFIED conformance engine (atlas #408): the same
    presence + content-rule pass the structure report uses, so the badge and the docs panel always
    agree, and it now covers subsections + content rules (not just top-level presence).
    ``checked=false`` when the type has no template."""
    from ..services import doc_rules

    _repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    conf = doc_rules.conformance_for_document(db, document)
    return {
        "checked": conf["checked"],
        "template_slug": conf["template_slug"],
        "conforms": conf["conforms"],
        "missing": [m["title"] for m in conf["missing"]],
        "rule_violations": conf["rule_violations"],
        "issues": conf["issues"],
    }


@router.get("/{doc_id}/requirements-coverage")
async def requirements_coverage_map(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Live requirements-coverage map for a spec: every acceptance criterion (PRD clause)
    bucketed by delivery. Advisory read model — nothing gates on it.

    Buckets per clause: done (met, implementing work merged) | met_unmerged | in_progress
    (an issue implements it) | not_started; waived clauses are shown but excluded from the
    denominator. ``summary.pct_done`` is the headline number."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = (
        db.query(Document)
        .filter(Document.id == doc_id, Document.repository_id == repository.id)
        .first()
    )
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    from ..services import requirements_coverage
    return requirements_coverage.compute_document_coverage(db, repository.id, document)


@router.post("/import-existing-files")
async def import_existing_files(
    owner: str,
    repo: str,
    folder_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Backfill (atlas #228): import already-uploaded parseable files (.md/.html/.pdf/.docx)
    in this repo as spec Documents, so pre-#220 uploads show up in Specs. Idempotent —
    skips a file whose derived title already has an active Document. Returns per-file
    outcomes ({counts, imported, skipped, failed}). Run intentionally per repo."""
    from ..services import doc_import
    from ..services.object_store import blob_store

    repository = get_repository_or_404(owner, repo, db, current_user)

    # Owner-only: bulk-creating Documents from every uploaded file is a workspace-owner
    # action (the UI hides the button for non-owners; enforce it here too).
    ws = (
        db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
        if repository.workspace_id else None
    )
    owner_id = ws.owner_id if ws else repository.owner_id
    if current_user.id != owner_id:
        raise HTTPException(
            status_code=403, detail="Only the workspace owner can import existing files."
        )

    q = db.query(FileAsset).filter(FileAsset.repository_id == repository.id)
    if folder_id:
        q = q.filter(FileAsset.folder_id == folder_id)
    assets = q.all()

    imported, skipped, failed = [], [], []
    for asset in assets:
        ext = ("." + asset.name.rsplit(".", 1)[-1].lower()) if "." in (asset.name or "") else ""
        if ext not in doc_import.SUPPORTED_EXTS:
            skipped.append({"file": asset.name, "reason": "unsupported type"})
            continue
        ver = (
            db.query(FileVersion).filter(FileVersion.id == asset.current_version_id).first()
            if asset.current_version_id else None
        )
        if ver is None or not ver.storage_key:
            failed.append({"file": asset.name, "reason": "no stored content"})
            continue
        try:
            content = blob_store.get_bytes(ver.storage_key)
            title, markdown = doc_import.parse_to_markdown(asset.name, content, ver.mime_type)
        except doc_import.DocImportError as e:
            skipped.append({"file": asset.name, "reason": str(e)})
            continue
        except Exception as e:  # blob fetch / decode failure
            failed.append({"file": asset.name, "reason": f"read failed: {e}"})
            continue
        exists = db.query(Document).filter(
            Document.repository_id == repository.id,
            Document.title == title,
            Document.context_status == ContextStatus.active,
        ).first()
        if exists is not None:
            skipped.append({"file": asset.name, "reason": "a document with this title already exists"})
            continue
        doc_data = DocumentCreate(
            title=title,
            folder_id=str(asset.folder_id) if asset.folder_id else None,
            content_text=markdown,
            content_json={"type": "doc", "format": "markdown", "source": markdown},
            content_html="",
            category="product-spec",
            summary=f"Imported from uploaded file {asset.name}",
        )
        try:
            await create_document(owner, repo, doc_data, db, current_user)
            imported.append({"file": asset.name, "title": title})
        except Exception as e:  # HTTPException (e.g. locked) or unexpected — record, keep going
            failed.append({"file": asset.name, "reason": f"create failed: {e}"})

    return {
        "counts": {"imported": len(imported), "skipped": len(skipped), "failed": len(failed)},
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
    }


@router.post("/import", response_model=DocumentDetailResponse, status_code=status.HTTP_201_CREATED)
async def import_document(
    owner: str,
    repo: str,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None),
    category: Optional[str] = Form("product-spec"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Import an uploaded file (.md/.html/.pdf/.docx) as a spec Document so it shows in Specs.

    Parses the file to markdown/text, then creates a Document via the normal create path
    (same-name → new revision, category resolution, chunking, spec extraction). Unparseable
    files (unsupported type, scanned PDF, empty, or a missing optional parser) return 422.
    """
    from ..services import doc_import

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")
    try:
        title, markdown = doc_import.parse_to_markdown(
            file.filename or "", contents, file.content_type
        )
    except doc_import.DocImportError as e:
        raise HTTPException(status_code=422, detail=str(e))

    doc_data = DocumentCreate(
        title=title,
        folder_id=folder_id or None,
        content_text=markdown,
        content_json={"type": "doc", "format": "markdown", "source": markdown},
        content_html="",
        category=category or None,
        summary=f"Imported from {file.filename}",
    )
    # Reuse the standard create path (revisioning, category, chunking, spec extraction).
    return await create_document(owner, repo, doc_data, db, current_user)


@router.post("", response_model=DocumentDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_document(
    owner: str,
    repo: str,
    doc_data: DocumentCreate,
    db: Session = Depends(get_db),
    # Agents (gpc_ API key) may create/upload docs — this is execution work, allowed by the
    # accountability model. Human-only doc actions (approve/supersede/deprecate/verify) keep
    # get_current_user + their internal _require_human checks.
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create a new document together with its first revision."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Validate folder belongs to this repository (if provided)
    if doc_data.folder_id is not None:
        folder = db.query(Folder).filter(
            Folder.id == doc_data.folder_id,
            Folder.repository_id == repository.id,
        ).first()
        if not folder:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Folder not found in this repository",
            )

    # Option B (same-name upload = new version): if an active document with the same
    # (folder, title) already exists, append a new REVISION to it instead of creating a
    # duplicate. If that document is LOCKED (an agent has picked it up), reject — its
    # working version must not change underneath the agent; revise after it is unlocked.
    existing_q = db.query(Document).filter(
        Document.repository_id == repository.id,
        Document.title == doc_data.title,
        Document.context_status == ContextStatus.active,
    )
    existing_q = (
        existing_q.filter(Document.folder_id.is_(None))
        if doc_data.folder_id is None
        else existing_q.filter(Document.folder_id == doc_data.folder_id)
    )
    existing = existing_q.first()
    if existing is not None:
        if existing.is_locked:
            locked_username = existing.locked_by.username if existing.locked_by else "an agent"
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=(
                    f"A document named '{doc_data.title}' is checked out by {locked_username}; "
                    "revise it after it is unlocked."
                ),
            )
        max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
            DocumentRevision.document_id == existing.id,
        ).scalar() or 0
        new_rev = DocumentRevision(
            document_id=existing.id,
            revision_number=max_rev + 1,
            editor_id=current_user.id,
            title=existing.title,
            content_json=doc_data.content_json,
            content_html=doc_data.content_html,
            content_text=doc_data.content_text,
            summary=doc_data.summary or f"Re-upload (revision {max_rev + 1})",
        )
        db.add(new_rev)
        db.flush()
        existing.current_revision_id = new_rev.id
        # Update category / template flag on re-upload when explicitly provided.
        if doc_data.category is not None or doc_data.category_id is not None:
            try:
                cat = document_categories.resolve(
                    db, repository.workspace_id,
                    category=doc_data.category, category_id=doc_data.category_id,
                )
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e))
            existing.category_id = cat.id if cat else None
        if doc_data.is_template:
            existing.is_template = True
        chunking.reindex_document(db, existing)
        activity_log.record_event(
            db, "document_revised", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value=existing.title, comment="same-name re-upload → new revision",
        )
        db.commit()
        db.refresh(existing)
        db.refresh(new_rev)
        _schedule_spec_extraction(existing.id)
        _schedule_spec_scoring(existing.id)
        _schedule_spec_structure(existing.id)
        _schedule_doc_embedding(existing.id)  # re-embed the rebuilt chunks for hybrid retrieval
        resp = DocumentDetailResponse.model_validate(existing)
        resp.current_revision = DocumentRevisionResponse.model_validate(new_rev)
        return resp

    # Resolve the editorial category (slug/name/id) against what this repo can see.
    try:
        category = document_categories.resolve(
            db, repository.workspace_id,
            category=doc_data.category, category_id=doc_data.category_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Resolve context taxonomy + provenance. When context_type is omitted, fall back to the
    # category's default_context_type (if categorized), else durable_knowledge.
    try:
        if doc_data.context_type:
            ctype = context_taxonomy.coerce_type(doc_data.context_type)
        elif category is not None:
            ctype = category.default_context_type
        else:
            ctype = context_taxonomy.coerce_type("durable_knowledge")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # If superseding another document, validate it belongs to this repository
    superseded = None
    if doc_data.supersedes_id is not None:
        # Superseding retires a document — a human-only accountability action (same rule as
        # POST /documents/{id}/supersede), so an agent can't do it through create either.
        _require_human(current_user)
        superseded = db.query(Document).filter(
            Document.id == doc_data.supersedes_id,
            Document.repository_id == repository.id,
        ).first()
        if not superseded:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="superseded document not found in this repository",
            )

    expires_at = doc_data.expires_at or context_taxonomy.default_expiry(ctype)

    # Scope: "workspace" shares the doc across the repo's workspace; "repo" keeps it local.
    if doc_data.scope not in ("repo", "workspace"):
        raise HTTPException(status_code=422, detail="scope must be 'repo' or 'workspace'")
    if doc_data.scope == "workspace" and not repository.workspace_id:
        raise HTTPException(status_code=422, detail="Repository is not in a workspace; cannot create workspace-scoped doc")
    # Docs are surfaced through the workspace Documents page, so stamp the repo's workspace on EVERY
    # doc that has one (both scopes) — that's what makes a repo-bound doc visible/openable there.
    # (None only when the repo isn't in a workspace.)
    workspace_id = repository.workspace_id

    # Create the document
    document = Document(
        repository_id=repository.id,
        workspace_id=workspace_id,
        folder_id=doc_data.folder_id,
        title=doc_data.title,
        author_id=current_user.id,
        context_type=ctype,
        authored_by_type=getattr(current_user, "user_type", "human") or "human",
        source_session_id=doc_data.source_session_id,
        derived_from=doc_data.derived_from,
        confidence=doc_data.confidence,
        expires_at=expires_at,
        supersedes_id=doc_data.supersedes_id,
        category_id=category.id if category else None,
        is_template=bool(doc_data.is_template),
    )
    db.add(document)
    db.flush()  # get document.id

    try:  # FGA placement: document#author (+ folder or repository). No-op while off.
        from ..rbac import fga
        fga.set_document_placement(
            document.id, current_user.username,
            folder_id=doc_data.folder_id, repo_id=repository.id,
        )
    except Exception:
        pass

    # Audit (gpm / MCP): log document creation to the shared activity trail (repo-scoped).
    activity_log.record_event(
        db, "document_created", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=document.title,
        comment=("workspace doc" if workspace_id else "repo doc"),
    )

    # Mark the superseded document so it drops out of default retrieval
    if superseded is not None:
        superseded.context_status = ContextStatus.superseded

    # Create the first revision
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=0,
        editor_id=current_user.id,
        title=doc_data.title,
        content_json=doc_data.content_json,
        content_html=doc_data.content_html,
        content_text=doc_data.content_text,
        summary=doc_data.summary or "Initial revision",
    )
    db.add(revision)
    db.flush()

    # Point document to current revision
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)  # build retrieval chunks
    db.commit()
    db.refresh(document)
    db.refresh(revision)

    _schedule_spec_extraction(document.id)  # draft AC + test specs for human review
    _schedule_spec_scoring(document.id)     # advisory quality scores (non-blocking)
    _schedule_spec_structure(document.id)   # required-structure coverage for the spec type
    _schedule_doc_embedding(document.id)    # pgvector-embed the new chunks for hybrid retrieval
    _schedule_onyx_index(document.id)        # index into the workspace KB (per-workspace project)

    # @mentions in the spec/document body (from the first revision's text).
    mentions.sync_mentions_safe(
        db, source_type="spec_body", source_id=document.id,
        text=doc_data.content_text, author_id=current_user.id, repository=repository,
    )

    resp = DocumentDetailResponse.model_validate(document)
    resp.current_revision = DocumentRevisionResponse.model_validate(revision)
    return resp


@router.get("/{doc_id}/participants")
async def get_document_participants(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Who can participate on this spec + the CALLER's own capability set (participation model P1,
    atlas #568). ``me.capabilities`` is the single source the UI uses to render controls; the same
    resolver backs new API/socket checks so all three agree."""
    from ..rbac import capabilities
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)

    def _row(u, role, source):
        return {"user_id": str(u.id), "username": u.username,
                "type": getattr(u, "user_type", "human") or "human", "role": role, "source": source}

    participants, seen = [], set()
    author = db.query(User).filter(User.id == document.author_id).first() if document.author_id else None
    if author:
        participants.append(_row(author, "owner", "author"))
        seen.add(author.id)
    # Direct doc-share grantees (invited participants). Folder-inherited / team / public grants are
    # honored for ACCESS but not enumerated here yet (P3 — surface inherited + team participants).
    shares = db.query(DocumentShare).filter(
        DocumentShare.document_id == document.id, DocumentShare.user_id.isnot(None)).all()
    if shares:
        users = {u.id: u for u in db.query(User).filter(
            User.id.in_([s.user_id for s in shares])).all()}
        for s in shares:
            u = users.get(s.user_id)
            if u and u.id not in seen:
                participants.append(_row(u, s.role, "share"))
                seen.add(u.id)

    me = {
        "user_id": str(current_user.id),
        "username": current_user.username,
        "type": getattr(current_user, "user_type", "human") or "human",
        "role": doc_access.effective_role(db, repository, document, current_user),
        "capabilities": sorted(capabilities.capabilities_for(db, repository, document, owner, current_user)),
    }
    return {"me": me, "participants": participants}


@router.get("/{doc_id}", response_model=DocumentDetailResponse)
async def get_document(
    owner: str,
    repo: str,
    doc_id: str,
    revision_number: Optional[int] = Query(None, description="Return this published version's content instead of the live one"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # agents may read linked docs (repo-access still enforced)
):
    """Get a document with its current revision content (or, with ``revision_number``, that
    published version's content in ``current_revision``)."""
    # Read allowed for repo members, reviewers, and viewer/editor share grantees (#259).
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)

    resp = DocumentDetailResponse.model_validate(document)

    if revision_number is not None:
        from ..services import revision_diff
        rev = revision_diff.published_revision(db, document, revision_number)
        if rev is None:
            raise HTTPException(status_code=404, detail=f"Version {revision_number} of this document not found")
        resp.current_revision = DocumentRevisionResponse.model_validate(rev)
    # Attach current revision content
    elif document.current_revision_id:
        revision = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id,
        ).first()
        if revision:
            resp.current_revision = DocumentRevisionResponse.model_validate(revision)

    # Attach the real revision history (newest first) so the UI stops falling back to
    # mock revisions. Summaries only — no content payload per revision. Flag which is live vs the
    # open draft so the Builder can badge them + show the draft banner.
    _live_id, _draft_id = document.current_revision_id, document.draft_revision_id
    resp.draft_revision_id = _draft_id
    if _draft_id:
        draft = db.query(DocumentRevision).filter(DocumentRevision.id == _draft_id).first()
        if draft:
            resp.draft_revision = DocumentRevisionResponse.model_validate(draft)
    resp.revisions = []
    for r in db.query(DocumentRevision).filter(
        DocumentRevision.document_id == document.id,
    ).order_by(DocumentRevision.revision_number.desc()).all():
        item = DocumentRevisionSummaryResponse.model_validate(r)
        item.is_live = (r.id == _live_id)
        item.is_draft = (r.id == _draft_id)
        resp.revisions.append(item)
    from ..services import document_lifecycle as _lifecycle
    _lifecycle.enrich_revisions(db, document, resp.revisions)
    resp.stage = _lifecycle.effective_stage(db, document)
    db.commit()   # persists lazily-seeded default stages/labels on first view

    # Workspace slug so the UI can resolve this doc's custom-metadata field definitions.
    ws = getattr(document, "workspace", None) or getattr(repository, "workspace", None)
    if ws is not None:
        resp.workspace_slug = ws.slug

    return resp


def _build_quality_report(db: Session, document: Document) -> SpecQualityReport:
    rows = spec_scoring.latest_scores(db, document.id)
    aggregate = round(sum(r.score for r in rows) / len(rows)) if rows else None
    return SpecQualityReport(
        document_id=document.id,
        revision_id=document.current_revision_id,
        aggregate=aggregate,
        scores=[SpecQualityScoreResponse.model_validate(r) for r in rows],
    )


def _repo_only_or_404(owner: str, repo: str, db: Session) -> Repository:
    """Fetch the repo WITHOUT an access check — for endpoints that then enforce a per-document
    grant (a share grantee may not have repo access). Callers MUST follow with a doc_access
    check (ensure_doc_read/ensure_doc_write)."""
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    return repository


def _resolve_doc_for_read(owner: str, repo: str, doc_id: str, db: Session, current_user: User):
    """(repository, document) if the user may READ the doc — a repo member, a reviewer on it,
    or a viewer/editor share grantee (doc or ancestor folder). 403 otherwise, 404 if missing."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, doc_access.doc_scope(repository),
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    # A workspace document (reached through this repo) follows the workspace rules, not repo membership.
    if document.repository_id is None:
        doc_access.ensure_doc_read(db, repository, document, current_user)
        return repository, document
    # member?
    try:
        ensure_repo_access(repository, current_user, db)
        return repository, document
    except HTTPException:
        pass
    # reviewer on this doc?
    if db.query(DocumentReview).filter(
        DocumentReview.document_id == doc_id, DocumentReview.reviewer_id == current_user.id,
    ).first():
        return repository, document
    # share grantee (viewer/editor) — via FGA when enabled, so per-user, team and public
    # grants (and inherited folder shares) all resolve; DB share table otherwise.
    if doc_access.effective_role(db, repository, document, current_user) is not None:
        return repository, document
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


def _resolve_document_or_404(owner: str, repo: str, doc_id: str, db: Session, current_user: User) -> Document:
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    return document


# ── live presence (who's viewing/editing this PRD right now) ─────────────────────

class PresenceHeartbeatBody(BaseModel):
    editing: bool = False


@router.post("/{doc_id}/presence/heartbeat")
async def doc_presence_heartbeat(owner: str, repo: str, doc_id: str,
                                 body: PresenceHeartbeatBody = PresenceHeartbeatBody(),
                                 db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user_or_api_key)):
    """Mark the current user present on this doc (``editing`` = actively typing vs just viewing) and
    return everyone present now. Ephemeral (Redis, ~30s TTL); the doc view beats this every ~15s."""
    _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    present = doc_presence.heartbeat(doc_id, user_id=str(current_user.id),
                                     name=current_user.username or "user", editing=body.editing)
    return {"present": present, "you": str(current_user.id)}


@router.get("/{doc_id}/presence")
async def doc_presence_list(owner: str, repo: str, doc_id: str,
                            db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user_or_api_key)):
    """Everyone currently present on this doc (fresh heartbeat within the TTL)."""
    _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    return {"present": doc_presence.list_present(doc_id), "you": str(current_user.id)}


@router.post("/{doc_id}/presence/leave")
async def doc_presence_leave(owner: str, repo: str, doc_id: str,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)):
    """Drop the current user from presence immediately (on close/blur). Best-effort."""
    _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    doc_presence.leave(doc_id, user_id=str(current_user.id))
    return {"ok": True}


@router.get("/{doc_id}/quality-scores", response_model=SpecQualityReport)
async def get_quality_scores(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Latest-revision advisory quality scores for a spec document (empty until scored)."""
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    return _build_quality_report(db, document)


@router.get("/{doc_id}/advisor", response_model=SpecAdvisorReport)
async def get_spec_advisor(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unified advisory report: the existing quality + structure analyses normalized into one
    list of actionable Findings (each with a status and a next action) + a summary.
    Read-time only, advisory — never gates a transition. Empty until the spec has been
    scored / structure-checked. (Tech-readiness joins as a third dimension later.)"""
    from ..services import spec_advisor
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    return spec_advisor.build_advisor_report(db, document)


@router.get("/{doc_id}/issues")
async def get_document_linked_issues(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Issues linked to this spec (the reverse of the issue→spec link), for a traceability
    tree on the spec page. Union of the issue↔document links (incl. create_task spec_id) and
    the doc's sections' linked_issue_id. Each carries `parent_number` — set only when the
    parent is ALSO linked to this spec — so the UI nests hierarchy without pulling in
    unrelated issues."""
    from ..services import issue_graph
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)

    ids: set = set()
    for row in db.execute(
        issue_document_table.select()
        .with_only_columns(issue_document_table.c.issue_id)
        .where(issue_document_table.c.document_id == document.id)
    ).all():
        ids.add(row[0])
    for (linked_id,) in db.query(SpecSection.linked_issue_id).filter(
        SpecSection.document_id == document.id,
        SpecSection.linked_issue_id.isnot(None),
    ).all():
        ids.add(linked_id)
    if not ids:
        return []

    issues = db.query(Issue).filter(
        Issue.id.in_(ids), Issue.repository_id == document.repository_id
    ).all()
    linked_numbers = {i.id: i.number for i in issues}

    out = []
    for i in issues:
        parent = issue_graph.get_parent(db, i.id)
        out.append({
            "id": str(i.id),
            "number": i.number,
            "title": i.title,
            "state": i.state.value if hasattr(i.state, "value") else str(i.state),
            "status": i.status,
            "type": i.type,
            # nest only within this spec's linked set (roots = parent not linked here)
            "parent_number": linked_numbers.get(parent.id) if parent else None,
        })
    out.sort(key=lambda x: x["number"])
    return out


@router.get("/{doc_id}/ac-attribution-suggestions")
async def get_ac_attribution_suggestions(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Evidence-derived AC→issue attribution proposals for this spec (atlas #361).

    Each proposal comes from an AC whose evidence is a PR URL that ``LinkedPullRequest``
    maps to a single issue differing from the AC's current attribution. Proposals only —
    apply them via the sibling POST (a human click is the accountable act)."""
    from ..services import ac_attribution
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    suggestions = ac_attribution.suggest_for_document(db, document, repository)
    # How many issues this spec could attribute to — the UI offers the (LLM) "by similarity"
    # path only when there are ≥2 to disambiguate; with 0-1, section inheritance is enough.
    candidate_issue_count = len(ac_attribution._doc_candidate_issues(db, document, repository))
    return {
        "document_id": str(document.id),
        "suggestions": suggestions,
        "count": len(suggestions),
        "candidate_issue_count": candidate_issue_count,
    }


@router.post("/{doc_id}/ac-attribution-suggestions/apply")
async def apply_ac_attribution_suggestions(
    owner: str,
    repo: str,
    doc_id: str,
    data: ACAttributionApply,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Apply evidence-derived attribution proposals (all, or the given ``ac_ids``).

    The server recomputes proposals and writes ``linked_issue_id`` itself, so the client
    can't attribute an AC to an arbitrary issue — it only chooses which proposals to accept."""
    from ..services import ac_attribution
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    applied = ac_attribution.apply_for_document(db, document, repository, data.ac_ids)
    db.commit()
    return {"document_id": str(document.id), "applied": applied, "count": len(applied)}


@router.post("/{doc_id}/ac-attribution-suggestions/semantic")
async def get_ac_attribution_semantic_suggestions(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """On-demand, LLM-assisted AC→issue attribution proposals for the no-evidence case
    (atlas #361). Matches each criterion to the best-fitting candidate issue by meaning.

    POST because it triggers an LLM call. Proposals only — the client applies each accepted
    one through the per-AC link-issue endpoint (which validates the issue), so the model
    never writes state itself. Returns an empty list when the LLM is unavailable."""
    from ..services import ac_attribution
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    suggestions = ac_attribution.suggest_semantic(db, document, repository)
    return {"document_id": str(document.id), "suggestions": suggestions, "count": len(suggestions)}


@router.post("/{doc_id}/quality-score", response_model=SpecQualityReport)
async def score_quality_now(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """On-demand: score the current revision synchronously and return the report.

    Advisory only — never gates a transition. No-ops (returns existing/empty scores) when
    the spec LLM is disabled."""
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    # score_document self-gates on the resolved per-workspace (or env) key; no-ops otherwise.
    spec_scoring.score_document(db, document)
    db.commit()
    return _build_quality_report(db, document)


def _build_structure_report(db: Session, document: Document) -> dict:
    from ..services import spec_structure
    slug = document.category.slug if getattr(document, "category", None) else None
    slug_used, rubric = spec_structure.get_rubric(slug, db=db, repository=getattr(document, "repository", None))
    checks = {c.element_key: c for c in spec_structure.latest_checks(db, document.id)}
    # Deterministic (keyless) presence — which template sections the doc actually has, by title —
    # so the structure report is useful even with no LLM key (atlas #372).
    import re as _re
    doc_titles = {
        _re.sub(r"\s+", " ", (s.title or "").strip().lower())
        for s in db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    }
    elements = []
    present = 0
    for pos, e in enumerate(rubric):
        c = checks.get(e["key"])
        if c is not None:
            st = c.status  # LLM verdict: present | weak | missing
        else:
            st = "present" if _re.sub(r"\s+", " ", (e["title"] or "").strip().lower()) in doc_titles else "missing"
        if st == "present":
            present += 1
        elements.append({
            "key": e["key"], "title": e["title"], "hint": e["hint"], "position": pos,
            "required": e.get("required", True),
            "status": st,  # present | weak | missing
            "rationale": c.rationale if c else None,
            "suggestion": c.suggestion if c else None,
            "evidence_span": c.evidence_span if c else None,
        })
    report = {
        "document_id": str(document.id),
        "category_slug": slug_used,
        "present": present,
        "total": len(rubric),
        "analyzed": bool(checks),
        "elements": elements,
    }
    # EARS requirement-syntax lint (atlas #381) — advisory, deterministic, ears-prd only.
    if slug_used == "ears-prd":
        from ..services import ears
        report["ears"] = ears.findings_for_document(db, document)
    # Unified structure conformance (atlas #408) — one engine (doc_rules.conformance) drives BOTH
    # this report and the #372 Builder /structure-lint badge, so presence + content rules agree.
    from ..services import doc_rules
    conf = doc_rules.conformance_for_document(db, document)
    report["rules"] = {"violations": len(conf["rule_violations"]), "findings": conf["rule_violations"]}
    report["conformance"] = {
        "checked": conf["checked"], "conforms": conf["conforms"],
        "missing": [m["title"] for m in conf["missing"]], "issues": conf["issues"],
    }
    return report


@router.get("/{doc_id}/structure")
async def get_structure(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Required-structure coverage for this spec's type (present/weak/missing per element +
    suggestions). The rubric is resolved from the document's category; advisory only."""
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    return _build_structure_report(db, document)


class ImportSpecRequest(BaseModel):
    format: str                       # one of spec_import.FORMATS (== category slug)
    text: str                         # the external file body (Spec Kit spec.md / gstack plan / …)
    title: Optional[str] = None


@router.post("/import")
async def import_spec(
    owner: str, repo: str,
    body: ImportSpecRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Import an external SDD file (Spec Kit / gstack / EARS) as a governed Document + SpecSections
    + draft ACs (incl. test-matrix table rows → ACs). `format` picks the category (atlas #382)."""
    from ..services import spec_import
    if body.format not in spec_import.FORMATS:
        raise HTTPException(status_code=422,
                            detail=f"format must be one of {list(spec_import.FORMATS)}")
    if not (body.text or "").strip():
        raise HTTPException(status_code=422, detail="text is empty")
    repository = get_repository_or_404(owner, repo, db, current_user)
    document, counts = spec_import.import_file(db, repository, current_user, body.format, body.text, body.title)
    return {
        "document_id": str(document.id),
        "title": document.title,
        "category_slug": body.format,
        "url": f"/{owner}/{repo}/docs/{document.id}",
        **counts,
    }


@router.get("/{doc_id}/export")
async def export_spec(
    owner: str, repo: str, doc_id: str,
    format: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Render this spec back to an external SDD file (`format`) — body sections preserved, the
    acceptance-criteria section regenerated from the governed ACs (a test-matrix table for gstack)."""
    from ..services import spec_import, spec_export
    if format not in spec_import.FORMATS:
        raise HTTPException(status_code=422,
                            detail=f"format must be one of {list(spec_import.FORMATS)}")
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    content = spec_export.export_document(db, document, format)
    fname = {"spec-kit-spec": "spec.md", "spec-kit-plan": "plan.md", "spec-kit-tasks": "tasks.md",
             "gstack-plan": "plan.md", "ears-prd": "prd.md"}.get(format, "spec.md")
    return {"format": format, "filename": fname, "content": content}


class AgentChatMessage(BaseModel):
    role: str
    content: str


class AgentChatRef(BaseModel):
    # A reference the chat picker attached: an issue (kind='issue', ref='#N'/'N') or a spec
    # (kind='doc', id=<uuid>). Bare `#N` in the message text is also picked up server-side.
    kind: str
    ref: Optional[str] = None
    id: Optional[str] = None


class AgentChatRequest(BaseModel):
    messages: list[AgentChatMessage]
    refs: Optional[list[AgentChatRef]] = None
    # Section-scoped ask (atlas — Spec Agent §3): a section title to focus on; when set, the response
    # also carries `proposed_section` (that section only), so the pane diffs/applies just it.
    target_section: Optional[str] = None


@router.post("/{doc_id}/agent/chat")
async def agent_chat(
    owner: str, repo: str, doc_id: str,
    body: AgentChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec Agent: one conversational turn over the spec. Returns {reply, proposed_content,
    enabled, resolved_refs}. Referenced issues (`#N`) / specs (picker refs) are resolved
    repo-scoped and injected as context (atlas #238). Generates only — applying a proposal
    creates a revision via the normal save path (human applies)."""
    from ..services import spec_agent, spec_chat
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    msgs = [m.model_dump() for m in body.messages]
    refs = [r.model_dump() for r in body.refs] if body.refs else None
    # Grounded, session-resumed reply from the VM agent when enabled (atlas #481); falls back to the
    # in-process spec_agent on disable / repo-less docs / any failure — same {reply, proposed_content}
    # contract either way, so the Builder chat is unchanged.
    try:
        result = spec_chat.reply(db, document, msgs, refs=refs)
    except Exception:
        result = None
    if result is None:
        result = spec_agent.chat(db, document, msgs, refs=refs)
    # Section-scoped (atlas — Spec Agent §3): when a section is targeted, extract JUST that section
    # from the full proposal (and the current doc) so the pane diffs + applies only it — unrelated
    # sections stay byte-for-byte. Best-effort; falls back to the full proposal when not found.
    if body.target_section and isinstance(result, dict) and result.get("proposed_content"):
        from ..services import doc_rules
        new_sec = doc_rules.extract_section(result["proposed_content"], body.target_section)
        if new_sec:
            cur = db.query(DocumentRevision).filter(
                DocumentRevision.id == document.current_revision_id
            ).first()
            cur_md = (cur.content_text if cur else "") or ""
            result = {
                **result,
                "proposed_section": {
                    "title": body.target_section,
                    "content": new_sec,
                    "current": doc_rules.extract_section(cur_md, body.target_section) or "",
                },
            }
    return result


@router.post("/{doc_id}/assistant")
async def assistant(
    owner: str, repo: str, doc_id: str,
    body: AgentChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Intent router (atlas #495, P1): classify the prompt and dispatch to the engine that owns it —
    spec_edit / qa / plan / clarify — returning a unified ``{intent, reply, …}`` the Builder renders.
    Propose-only: spec_edit yields a proposed revision (human applies), plan hands back an
    ``action`` to open the planner. The router never mutates."""
    from ..services import intent_router
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    return intent_router.route(
        db, document,
        [m.model_dump() for m in body.messages],
        refs=[r.model_dump() for r in body.refs] if body.refs else None,
    )


@router.post("/{doc_id}/structure-check")
async def run_structure_check(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """On-demand: analyze the current revision against its type's required structure and
    return coverage. Self-gates on the resolved Anthropic key; no-ops otherwise."""
    from ..services import spec_structure
    document = _resolve_document_or_404(owner, repo, doc_id, db, current_user)
    spec_structure.analyze_document(db, document)
    db.commit()
    return _build_structure_report(db, document)


@router.patch("/{doc_id}", response_model=DocumentResponse)
async def update_document(
    owner: str,
    repo: str,
    doc_id: str,
    doc_data: DocumentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update document metadata (title and/or folder)."""
    repository = _repo_only_or_404(owner, repo, db)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    doc_access.ensure_doc_write(db, repository, document, current_user)

    # Validate folder if changing
    update_dict = doc_data.model_dump(exclude_unset=True)
    if "folder_id" in update_dict and update_dict["folder_id"] is not None:
        folder = db.query(Folder).filter(
            Folder.id == update_dict["folder_id"],
            Folder.repository_id == repository.id,
        ).first()
        if not folder:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Folder not found in this repository",
            )

    # Coerce/validate context_type if it is being changed
    if "context_type" in update_dict and update_dict["context_type"] is not None:
        try:
            update_dict["context_type"] = context_taxonomy.coerce_type(update_dict["context_type"])
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    if update_dict.get("collaboration_mode") not in (None, "async", "live"):
        raise HTTPException(status_code=422, detail="collaboration_mode must be 'async' or 'live'")

    # Category is not a plain column: resolve slug/name/id → category_id. An empty-string
    # 'category' (or explicit category_id=None) clears the category.
    cat_provided = "category" in update_dict or "category_id" in update_dict
    cat_str = update_dict.pop("category", None)
    cat_id = update_dict.pop("category_id", None)
    if cat_provided:
        if not cat_str and cat_id is None:
            document.category_id = None
        else:
            try:
                cat = document_categories.resolve(
                    db, repository.workspace_id, category=cat_str, category_id=cat_id)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e))
            document.category_id = cat.id if cat else None

    for field, value in update_dict.items():
        setattr(document, field, value)

    db.commit()
    db.refresh(document)

    return DocumentResponse.model_validate(document)


@router.patch("/{doc_id}/properties", response_model=DocumentResponse)
async def update_document_properties(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentPropertiesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set custom metadata VALUES on a document (DMS governance). Merged by key into
    ``document.properties``; a null value clears that key. NOT lock-gated — metadata is
    governance data about the doc, not the frozen spec structure."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)

    current = dict(document.properties or {})
    for k, v in (data.properties or {}).items():
        if v is None:
            current.pop(k, None)
        else:
            current[k] = v
    document.properties = current
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/legal-hold", response_model=DocumentResponse)
async def set_document_legal_hold(
    owner: str,
    repo: str,
    doc_id: str,
    data: LegalHoldRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Place or release a legal hold (DMS governance). Under hold, the doc cannot be hard-deleted
    (nor expired) regardless of retention. Write access required."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    document.legal_hold = bool(data.on)
    document.legal_hold_reason = (data.reason or None) if data.on else None
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/retention", response_model=DocumentResponse)
async def set_document_retention(
    owner: str,
    repo: str,
    doc_id: str,
    data: RetentionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set or clear a retention date (DMS governance). Before the date the doc cannot be deleted;
    after it, the doc may be disposed. ``retention_until=None`` clears retention."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    document.retention_until = data.retention_until
    document.retention_reason = (data.reason or None) if data.retention_until else None
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


# ── Routed sign-off (DMS governance approval workflow) ───────────────────────

def _get_doc_in_repo_or_404(repository, doc_id: str, db: Session) -> Document:
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


def _recompute_signoff_rollup(document: Document, db: Session) -> None:
    """Roll the per-approver sign-off rows up into Document.signoff_status: any rejection →
    'rejected'; all approved (>=1 row) → 'approved'; otherwise 'pending'. NULL when nothing is
    routed. Lock + signed_off_at are applied by the decision endpoint on the transition to approved."""
    rows = db.query(DocumentSignoff).filter(DocumentSignoff.document_id == document.id).all()
    if not rows:
        document.signoff_status = None
        document.signed_off_at = None
    elif any(r.status == "rejected" for r in rows):
        document.signoff_status = "rejected"
        document.signed_off_at = None
    elif all(r.status == "approved" for r in rows):
        document.signoff_status = "approved"
    else:
        document.signoff_status = "pending"
        document.signed_off_at = None


@router.post("/{doc_id}/signoff/request", response_model=DocumentResponse)
async def request_signoff(
    owner: str,
    repo: str,
    doc_id: str,
    data: SignoffRequestInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Route a document to human approvers for formal sign-off (DMS governance). The given set is
    authoritative: approvers no longer listed are dropped and listed approvers are (re)set to
    pending — so re-routing after changes starts a fresh round. Write access + human required."""
    repository = _repo_only_or_404(owner, repo, db)
    document = _get_doc_in_repo_or_404(repository, doc_id, db)
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _require_human(current_user)

    users = db.query(User).filter(User.username.in_(data.approver_usernames)).all()
    humans = [u for u in users if getattr(u, "user_type", "human") != "agent"]
    if not humans:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid human approvers found for the given usernames",
        )
    approver_ids = {u.id for u in humans}
    existing = {
        r.approver_id: r
        for r in db.query(DocumentSignoff).filter(DocumentSignoff.document_id == document.id).all()
    }
    for aid, row in existing.items():
        if aid not in approver_ids:
            db.delete(row)
    for u in humans:
        row = existing.get(u.id)
        if row is None:
            db.add(DocumentSignoff(
                document_id=document.id,
                approver_id=u.id,
                requested_by_id=current_user.id,
                status="pending",
            ))
        else:
            row.status = "pending"
            row.note = None
            row.decided_at = None
            row.requested_by_id = current_user.id
    document.signoff_status = "pending"
    document.signed_off_at = None
    db.flush()
    _recompute_signoff_rollup(document, db)
    db.commit()
    db.refresh(document)

    await event_bus.emit("signoff_requested", {
        "document": {"id": str(document.id), "title": document.title},
        "approver_ids": [str(a) for a in approver_ids],
        "note": data.note,
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/signoff/decision", response_model=DocumentResponse)
async def submit_signoff_decision(
    owner: str,
    repo: str,
    doc_id: str,
    data: SignoffDecisionInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A routed approver records their approve/reject decision (DMS governance). Only the routed
    human approver may act, on their own row. When every routed approver has approved, the document
    becomes approved-of-record — LOCKED (frozen) and human-attested; any rejection flips it to
    'rejected'."""
    repository = _repo_only_or_404(owner, repo, db)
    document = _get_doc_in_repo_or_404(repository, doc_id, db)
    _require_human(current_user)

    row = db.query(DocumentSignoff).filter(
        DocumentSignoff.document_id == document.id,
        DocumentSignoff.approver_id == current_user.id,
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a routed approver for this document",
        )
    row.status = data.decision
    row.note = (data.note or None)
    row.decided_at = func.now()

    # An approval is also a human attestation of correctness (raises the verified_by_human tier).
    if data.decision == "approved":
        exists = db.query(DocumentVerification).filter(
            DocumentVerification.document_id == document.id,
            DocumentVerification.verifier_id == current_user.id,
        ).first()
        if exists is None:
            db.add(DocumentVerification(
                document_id=document.id,
                verifier_id=current_user.id,
                verifier_type="human",
            ))
            db.flush()
        _recompute_human_verification(document, db)

    db.flush()
    _recompute_signoff_rollup(document, db)
    if document.signoff_status == "approved" and document.signed_off_at is None:
        document.signed_off_at = func.now()
        if not document.is_locked:
            document.is_locked = True
            document.locked_by_id = current_user.id
            document.locked_at = func.now()
            document.lock_reason = "Signed off (approved of record)"
            db.add(DocumentLockLog(
                document_id=document.id, action="lock", user_id=current_user.id,
                reason="signoff: approved of record",
            ))
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.get("/{doc_id}/signoffs")
async def list_signoffs(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List the routed approvers + their decisions, plus the document's rollup sign-off status."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = _get_doc_in_repo_or_404(repository, doc_id, db)
    rows = db.query(DocumentSignoff).filter(
        DocumentSignoff.document_id == document.id,
    ).order_by(DocumentSignoff.created_at).all()
    return {
        "signoff_status": document.signoff_status,
        "signed_off_at": document.signed_off_at,
        "signoffs": [DocumentSignoffResponse.model_validate(r) for r in rows],
    }


@router.post("/{doc_id}/signoff/cancel", response_model=DocumentResponse)
async def cancel_signoff(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Clear a document's sign-off routing (DMS governance): removes all approver rows and resets
    signoff_status. Does not unlock a doc that was already signed off — use /unlock for that. Write
    access + human required."""
    repository = _repo_only_or_404(owner, repo, db)
    document = _get_doc_in_repo_or_404(repository, doc_id, db)
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _require_human(current_user)
    db.query(DocumentSignoff).filter(DocumentSignoff.document_id == document.id).delete()
    document.signoff_status = None
    document.signed_off_at = None
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a document and all its revisions."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Soft-delete invariant: a document must not be hard-deleted (which destroys its
    # revisions/history) once it is either
    #   (a) PICKED UP by an agent — locked (agent_ready) or referenced by a run's pinned
    #       spec revision, or
    #   (b) SHARED beyond this repo — workspace-scoped (promoted) or shared with specific
    #       users — so a shared/consumed asset can't be yanked out from under everyone who
    #       relies on it.
    # In those cases deprecate it instead (soft delete) so provenance/history survive for
    # everyone who can see it. Untouched, repo-private drafts may still be hard-deleted.
    from ..models.agent_trace import AgentRun
    picked_up = bool(document.is_locked)
    if not picked_up:
        picked_up = db.query(AgentRun.id).join(
            DocumentRevision, AgentRun.spec_revision_id == DocumentRevision.id
        ).filter(DocumentRevision.document_id == document.id).first() is not None
    shared = document.workspace_id is not None
    if not shared:
        shared = db.query(DocumentShare.id).filter(
            DocumentShare.document_id == document.id
        ).first() is not None
    if picked_up or shared:
        reasons = []
        if picked_up:
            reasons.append("picked up by an agent")
        if shared:
            reasons.append("shared (workspace-scoped or shared with users)")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Document is {' and '.join(reasons)} and cannot be hard-deleted. "
                "Deprecate it instead (soft delete)."
            ),
        )

    # Records management (DMS governance): legal hold blocks deletion outright; active retention
    # blocks it until the retention date passes. Hold overrides everything.
    if document.legal_hold:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is under legal hold and cannot be deleted — release the hold first.")
    if document.retention_until is not None:
        from datetime import datetime, timezone as _tz
        if document.retention_until > datetime.now(_tz.utc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(f"Document is under retention until "
                        f"{document.retention_until.date().isoformat()} and cannot be deleted yet."))

    # Delete all revisions first (cascade should handle, but be explicit)
    db.query(DocumentRevision).filter(
        DocumentRevision.document_id == document.id,
    ).delete()

    db.delete(document)
    db.commit()


# ── Context supply chain: lifecycle endpoints (Phase 0) ────────────────────


@router.post("/{doc_id}/supersede", response_model=DocumentResponse)
async def supersede_document(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentSupersedeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark another document as superseded by this one. The superseded unit is kept
    for history but drops out of default retrieval. Retiring a context unit removes it
    from the supply chain for every downstream agent, so it is a human-accountable
    release action — agents may verify, but only a human can supersede."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    _require_human(current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if str(data.superseded_id) == str(doc_id):
        raise HTTPException(status_code=422, detail="A document cannot supersede itself")

    superseded = db.query(Document).filter(
        Document.id == data.superseded_id,
        Document.repository_id == repository.id,
    ).first()
    if not superseded:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Superseded document not found")

    document.supersedes_id = superseded.id
    superseded.context_status = ContextStatus.superseded
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/deprecate", response_model=DocumentResponse)
async def deprecate_document(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentDeprecateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a document deprecated — never hard-deleted, just excluded from default
    retrieval. Like supersede, retiring a unit is a human-accountable release action;
    agents may verify but only a human can deprecate."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    _require_human(current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    document.context_status = ContextStatus.deprecated
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


def _recompute_human_verification(document: Document, db: Session) -> None:
    """Keep Document.verified_by_human (the top retrieval-authority tier) in sync with
    the verification rows: it is True iff at least one HUMAN verification remains. Agent
    verifications are recorded but never set this flag — accountability sits with humans."""
    human = (
        db.query(DocumentVerification)
        .filter(
            DocumentVerification.document_id == document.id,
            DocumentVerification.verifier_type != "agent",
        )
        .order_by(DocumentVerification.created_at.desc())
        .first()
    )
    document.verified_by_human = human is not None
    document.verified_by_id = human.verifier_id if human else None
    document.verified_at = human.created_at if human else None


@router.post("/{doc_id}/verify", response_model=DocumentResponse)
async def verify_document(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record the caller's verification of a context unit. Both humans and agents may
    verify, and multiple verifiers can each attest independently (one attestation per
    verifier — idempotent). Only a HUMAN verification raises the document's authority
    in retrieval ranking; agent verifications are recorded but do not. No verifier can
    override another's attestation."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    verifier_type = "agent" if acts_as_agent(current_user) else "human"
    existing = db.query(DocumentVerification).filter(
        DocumentVerification.document_id == document.id,
        DocumentVerification.verifier_id == current_user.id,
    ).first()
    if existing is None:
        db.add(DocumentVerification(
            document_id=document.id,
            verifier_id=current_user.id,
            verifier_type=verifier_type,
        ))
        db.flush()
    if verifier_type == "human":
        _recompute_human_verification(document, db)
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.get("/{doc_id}/verifications", response_model=list[DocumentVerificationResponse])
async def list_document_verifications(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List every verifier's attestation on this document (human and agent)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return db.query(DocumentVerification).filter(
        DocumentVerification.document_id == document.id,
    ).order_by(DocumentVerification.created_at).all()


@router.delete("/{doc_id}/verify", response_model=DocumentResponse)
async def revoke_document_verification(
    owner: str,
    repo: str,
    doc_id: str,
    verifier_id: Optional[str] = Query(None, description="Whose verification to revoke; defaults to the caller's own"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a verification. A verifier can always revoke their OWN; an agent can
    never touch another verifier's attestation. Only a human (who carries
    accountability) may revoke someone else's verification."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    target_id = verifier_id or str(current_user.id)
    if str(target_id) != str(current_user.id) and acts_as_agent(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agents can only revoke their own verification; they cannot override another verifier",
        )

    verification = db.query(DocumentVerification).filter(
        DocumentVerification.document_id == document.id,
        DocumentVerification.verifier_id == target_id,
    ).first()
    if not verification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification not found")

    db.delete(verification)
    db.flush()
    _recompute_human_verification(document, db)
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/scope", response_model=DocumentResponse)
async def set_document_scope(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentScopeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Promote a document to workspace scope (shared across the workspace) or demote it
    back to repo scope (private to this repo)."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    if data.scope not in ("repo", "workspace"):
        raise HTTPException(status_code=422, detail="scope must be 'repo' or 'workspace'")

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if data.scope == "workspace":
        if not repository.workspace_id:
            raise HTTPException(status_code=422, detail="Repository is not in a workspace")
        document.workspace_id = repository.workspace_id
    else:
        document.workspace_id = None

    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


def _resolve_user(db: Session, ident: str):
    """Resolve a user by id (UUID), EMAIL (contains @), or username. Returns the User or None.
    The share dialogs invite by 'username or email', so email must resolve too."""
    ident = (ident or "").strip()
    if not ident:
        return None
    import uuid as _uuid
    from sqlalchemy import func
    if "@" in ident:
        return db.query(User).filter(func.lower(User.email) == ident.lower()).first()
    try:
        return db.query(User).filter(User.id == _uuid.UUID(ident)).first()
    except (ValueError, AttributeError):
        return db.query(User).filter(User.username == ident).first()


@router.post("/{doc_id}/transfer", response_model=DocumentResponse)
async def transfer_document_owner(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentTransferRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reassign a document's author (ownership attribution) to another workspace member.

    ``author_id`` is otherwise set once at creation and never changes — this is the sole
    transfer path, and it unblocks offboarding (author_id is a RESTRICT FK, so a user who
    authored specs can't be deleted until their docs are handed off). Human-only; the
    caller must be the repo owner or hold a workspace owner/admin role (a reviewer must
    NOT be able to reassign ownership). Attribution only — access stays role-based."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    _require_human(current_user)

    # Authority: repo owner, or an owner/admin role in the workspace. (Deliberately NOT
    # the assigned-reviewer path in _require_engineer — reviewing ≠ reassigning ownership.)
    if repository.owner_id != current_user.id:
        roles = get_user_roles(current_user.username, owner) or []
        if not any(r in ("owner", "admin") for r in roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the repo owner or a workspace owner/admin can transfer a document",
            )

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    target = _resolve_user(db, data.new_author)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")

    # The new owner must be able to access this repo (a member of its workspace / a grantee).
    try:
        ensure_repo_access(repository, target, db)
    except HTTPException:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Target user is not a member of this repository's workspace",
        )

    if document.author_id == target.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Document is already owned by that user",
        )

    prev_author_id = document.author_id
    document.author_id = target.id
    # Hand a dangling edit-lock held by the previous owner to the new owner so it
    # doesn't strand on someone who no longer owns the doc.
    if document.is_locked and document.locked_by_id == prev_author_id:
        document.locked_by_id = target.id

    activity_log.record_event(
        db, "document_ownership_transferred", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        old_value=str(prev_author_id), new_value=str(target.id),
        comment=f"author → {target.username}",
    )
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


# ── Revision endpoints ────────────────────────────────────────────────────


@router.post("/{doc_id}/revisions", response_model=DocumentRevisionResponse, status_code=status.HTTP_201_CREATED)
async def create_revision(
    owner: str,
    repo: str,
    doc_id: str,
    rev_data: DocumentRevisionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new revision for a document."""
    # Editors (repo members or editor share grantees) may write; viewers get 403 (#259).
    repository = _repo_only_or_404(owner, repo, db)

    document = db.query(Document).filter(
        Document.id == doc_id,
        doc_access.doc_scope(repository),
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    doc_access.ensure_doc_write(db, repository, document, current_user)

    # Check if document is locked
    if document.is_locked:
        locked_username = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(
            status_code=423,
            detail=f"Document is locked by {locked_username}. Unlock it first to make changes.",
        )

    # Workspace policy (agent-readiness M2.2): an agent's edit lands as a draft a person publishes.
    from ..core.actors import acts_as_agent
    from ..services import agent_changes
    if not rev_data.draft and acts_as_agent(current_user) and agent_changes.drafts_required(db, document, repository):
        rev_data.draft = True

    from ..services.document_versions import lock_document, source_number
    document = lock_document(db, document)
    base_number = source_number(db, document, rev_data.base_revision_number)

    # Determine next revision number
    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
    ).scalar() or 0

    # Section-scoped apply (atlas — Spec Agent §3): splice the one section into the base revision
    # server-side (single source of truth) so only that section changes; content_* may be omitted.
    # In draft mode the base is the DRAFT head (so edits accumulate) — otherwise the live/current one.
    base_rev_id = (document.draft_revision_id or document.current_revision_id) \
        if rev_data.draft else document.current_revision_id
    if rev_data.section_title and rev_data.section_content is not None:
        from ..services import doc_rules
        cur = db.query(DocumentRevision).filter(DocumentRevision.id == base_rev_id).first()
        base_md = (cur.content_text if cur else "") or ""
        spliced = doc_rules.splice_section(base_md, rev_data.section_title, rev_data.section_content)
        content_text = spliced
        content_html = spliced
        content_json = {"type": "doc", "format": "markdown", "source": spliced}
        summary = rev_data.summary or f'Applied Spec Agent change to "{rev_data.section_title}"'
    else:
        content_text = rev_data.content_text
        content_html = rev_data.content_html
        content_json = rev_data.content_json
        summary = rev_data.summary

    # Draft mode (atlas — draft/publish workflow): stage into the working draft WITHOUT touching the live
    # version or the KB/agents. One draft row per doc — overwrite it in place as edits accumulate; Publish
    # later freezes it as the new current, Discard drops it. No reindex/extraction/embedding until publish.
    if rev_data.draft:
        draft = (db.query(DocumentRevision)
                 .filter(DocumentRevision.id == document.draft_revision_id).first()
                 if document.draft_revision_id else None)
        if draft is not None:
            if rev_data.base_revision_number is not None:
                draft.base_revision_number = base_number
            draft.title = document.title
            draft.content_json = content_json
            draft.content_html = content_html
            draft.content_text = content_text
            draft.summary = summary
            draft.editor_id = current_user.id
        else:
            draft = DocumentRevision(
                document_id=document.id, revision_number=max_rev + 1,
                base_revision_number=base_number,
                editor_id=current_user.id, title=document.title,
                content_json=content_json, content_html=content_html,
                content_text=content_text, summary=summary,
            )
            db.add(draft)
            db.flush()
            document.draft_revision_id = draft.id
        db.commit()
        db.refresh(draft)
        return DocumentRevisionResponse.model_validate(draft)

    revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        base_revision_number=base_number,
        editor_id=current_user.id,
        title=document.title,
        content_json=content_json,
        content_html=content_html,
        content_text=content_text,
        summary=summary,
    )
    db.add(revision)
    db.flush()

    # Update document pointer
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)  # rebuild retrieval chunks for new content
    db.commit()
    db.refresh(revision)

    _schedule_spec_extraction(document.id)  # re-draft AC + test specs for human review
    _schedule_spec_scoring(document.id)     # re-score quality for the new revision
    _schedule_spec_structure(document.id)   # re-check required-structure coverage
    _schedule_doc_embedding(document.id)    # pgvector-embed the new chunks for hybrid retrieval
    _schedule_onyx_index(document.id)        # re-index new content into the workspace KB

    # Emit automation event so document_revised rules fire.
    await event_bus.emit("document_revised", {
        "document": {"id": str(document.id), "title": document.title},
        "revision": {
            "id": str(revision.id),
            "number": revision.revision_number,
            "summary": revision.summary,
        },
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })

    return DocumentRevisionResponse.model_validate(revision)


# ── Draft version workflow (atlas — stage a next version in chat, then publish/discard) ──


class PublishDraftRequest(BaseModel):
    # Optional human rationale for THIS published version — the "why" — stored as the published
    # revision's summary (shown in Version history). Blank/omitted → keep the draft's existing summary.
    # Mirrors the workspace-scoped publish (atlas — prompt-for-rationale-on-publish).
    summary: Optional[str] = Field(None, max_length=500)


def _agent_may_edit(document, current_user) -> None:
    """Agents publish/discard drafts under the same rule as their other edits: only while the spec is
    unapproved (draft / needs_rework) and unlocked. Humans are unaffected."""
    if acts_as_agent(current_user):
        from .agent import _ensure_may_edit_structure
        _ensure_may_edit_structure(document, current_user)


@router.post("/{doc_id}/publish", response_model=DocumentRevisionResponse)
async def publish_draft(
    owner: str,
    repo: str,
    doc_id: str,
    body: Optional[PublishDraftRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Publish the working draft: promote the draft revision to the live/current version. THIS is when
    the KB/agents/readiness catch up (reindex + re-extract / score / structure / embed). 400 if there's
    no open draft. An optional ``summary`` in the body records the human's rationale and becomes the
    published revision's summary (the "why", in Version history)."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, doc_access.doc_scope(repository)).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _agent_may_edit(document, current_user)
    from ..services import agent_changes
    agent_changes.ensure_may_publish(db, document, repository, current_user)
    from ..services.document_versions import lock_document, prepare_publish
    document = lock_document(db, document)
    if document.is_locked:
        locked_username = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(status_code=423,
                            detail=f"Document is locked by {locked_username}. Unlock it first to make changes.")
    if not document.draft_revision_id:
        raise HTTPException(status_code=400, detail="No draft to publish — make an edit in the draft first.")
    draft = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.draft_revision_id).first()
    if draft is None:
        document.draft_revision_id = None
        db.commit()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft revision not found.")

    prepare_publish(db, document, draft)
    rationale = ((body.summary if body else None) or "").strip()
    if rationale:  # the human's "why" becomes this version's summary, replacing the AI-worded one
        draft.summary = rationale[:500]
    document.current_revision_id = draft.id
    document.draft_revision_id = None
    chunking.reindex_document(db, document)  # the draft is now live — rebuild retrieval chunks
    db.commit()
    db.refresh(draft)

    _schedule_spec_extraction(document.id)  # re-draft AC + test specs for the newly-live content
    _schedule_spec_scoring(document.id)     # re-score quality for the published revision
    _schedule_spec_structure(document.id)   # re-check required-structure coverage
    _schedule_doc_embedding(document.id)    # pgvector-embed the newly-live content
    _schedule_onyx_index(document.id)        # re-index into the workspace KB

    await event_bus.emit("document_revised", {
        "document": {"id": str(document.id), "title": document.title},
        "revision": {"id": str(draft.id), "number": draft.revision_number, "summary": draft.summary},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })
    return DocumentRevisionResponse.model_validate(draft)


@router.delete("/{doc_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard_draft(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Discard the working draft: drop the staged revision, leaving the live version untouched.
    Idempotent — returns 204 even when there's no open draft."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, doc_access.doc_scope(repository)).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _agent_may_edit(document, current_user)
    from ..services.document_versions import lock_document
    document = lock_document(db, document)
    draft_id = document.draft_revision_id
    if draft_id:
        document.draft_revision_id = None
        db.flush()
        db.query(DocumentRevision).filter(
            DocumentRevision.id == draft_id,
            DocumentRevision.document_id == document.id,
        ).delete(synchronize_session=False)
        db.commit()
    return None


# ── Real-time collaborative editing (atlas #602, epic #597 Phase 1) ────────


async def _create_markdown_revision(
    db: Session, document: Document, repository: Repository, md: str, editor: User, summary: str,
) -> DocumentRevision:
    """Commit ``md`` as the document's next revision (markdown-backed content_json), advance the
    current-revision pointer, re-index/re-embed, and emit ``document_revised`` — the same durable path
    as ``create_revision``'s whole-doc branch. Reused for CRDT snapshots (#602)."""
    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
    ).scalar() or 0
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        editor_id=editor.id,
        title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": md},
        content_html=md,
        content_text=md,
        summary=summary,
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)
    db.commit()
    db.refresh(revision)

    _schedule_spec_extraction(document.id)
    _schedule_spec_scoring(document.id)
    _schedule_spec_structure(document.id)
    _schedule_doc_embedding(document.id)
    _schedule_onyx_index(document.id)
    await event_bus.emit("document_revised", {
        "document": {"id": str(document.id), "title": document.title},
        "revision": {"id": str(revision.id), "number": revision.revision_number, "summary": revision.summary},
        "actor": {"id": str(editor.id), "username": editor.username},
        "repository": {"id": str(repository.id)},
    })
    return revision


@router.post("/{doc_id}/collab-token")
async def mint_collab_token(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mint a short-lived token + the Hocuspocus URL for real-time co-editing this doc (#602).

    Gated by ``COLLAB_EDIT_ENABLED`` and by doc write-access (only editors get an edit session). The
    room name is the doc id; the token pins the holder to it. 403 when the feature is off or the
    service URL isn't configured, so the web editor cleanly falls back to single-writer (async)."""
    if not settings.COLLAB_EDIT_ENABLED or not settings.HOCUSPOCUS_URL:
        raise HTTPException(status_code=403, detail="Real-time collaboration is not enabled")

    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)

    token = create_collab_token(current_user.id, doc_id=str(document.id),
                                name=current_user.username, role="editor")
    return {
        "token": token,
        "url": settings.HOCUSPOCUS_URL,
        "room": str(document.id),
        "user": {"id": str(current_user.id), "name": current_user.username},
        "collaboration_mode": document.collaboration_mode,
    }


class CollabSnapshotInput(BaseModel):
    content_text: str
    summary: Optional[str] = None


@router.post("/{doc_id}/collab-snapshot")
async def snapshot_collab_document(
    owner: str,
    repo: str,
    doc_id: str,
    data: CollabSnapshotInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Persist the current live (CRDT) content as a DocumentRevision (#602). The connected client
    drives this — debounced, and elected single-writer among peers — so live editing stays in Yjs
    while the durable history lives in DocumentRevision. Editors only; no-op (skipped) when the
    content matches the current revision so idle sessions don't spawn empty revisions."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)

    cur = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.current_revision_id
    ).first()
    if cur and (cur.content_text or "") == data.content_text:
        return {"status": "unchanged", "revision_number": cur.revision_number}

    revision = await _create_markdown_revision(
        db, document, repository, data.content_text, current_user,
        data.summary or f"Live co-editing snapshot by {current_user.username}",
    )
    return {"status": "snapshotted", "revision_number": revision.revision_number}


@router.get("/{doc_id}/revisions", response_model=list[DocumentRevisionSummaryResponse])
async def list_revisions(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # agents may read linked docs (repo-access still enforced)
):
    """List revision history for a document (newest first, without content)."""
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    revisions = db.query(DocumentRevision).filter(
        DocumentRevision.document_id == document.id,
    ).order_by(DocumentRevision.revision_number.desc()).all()

    live_id, draft_id = document.current_revision_id, document.draft_revision_id
    out = []
    for r in revisions:
        item = DocumentRevisionSummaryResponse.model_validate(r)
        item.is_live = (r.id == live_id)
        item.is_draft = (r.id == draft_id)
        out.append(item)
    from ..services import document_lifecycle as _lifecycle
    _lifecycle.enrich_revisions(db, document, out)
    return out


@router.get("/{doc_id}/revisions/diff")
async def diff_revisions(
    owner: str,
    repo: str,
    doc_id: str,
    from_revision: int = Query(..., ge=0),
    to_revision: int = Query(..., ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Compare two published versions: a unified diff of the text (bounded — ``truncated`` says if
    it was cut) plus a section-level summary of what was added / removed / modified. Declared before
    ``/revisions/{revision_id}`` so 'diff' isn't captured as an id."""
    from ..services import revision_diff
    _repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    old = revision_diff.published_revision(db, document, from_revision)
    new = revision_diff.published_revision(db, document, to_revision)
    missing = [n for n, r in ((from_revision, old), (to_revision, new)) if r is None]
    if missing:
        raise HTTPException(status_code=404, detail=f"Version {missing[0]} of this document not found")
    old_t, new_t = revision_diff.revision_text(old), revision_diff.revision_text(new)
    diff, truncated = revision_diff.unified_diff(old_t, new_t, from_label=f"v{from_revision}",
                                                 to_label=f"v{to_revision}")
    return {"document_id": str(document.id), "from_revision": from_revision, "to_revision": to_revision,
            "sections": revision_diff.section_summary(old_t, new_t), "diff": diff, "truncated": truncated}


@router.get("/{doc_id}/revisions/{revision_id}", response_model=DocumentRevisionResponse)
async def get_revision(
    owner: str,
    repo: str,
    doc_id: str,
    revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Full content of one revision (the summaries list omits content; the diff/restore UI
    fetches a specific revision's body through here)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    revision = (
        db.query(DocumentRevision)
        .join(Document, Document.id == DocumentRevision.document_id)
        .filter(
            DocumentRevision.id == revision_id,
            DocumentRevision.document_id == doc_id,
            Document.repository_id == repository.id,
        )
        .first()
    )
    if not revision:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Revision not found")
    return DocumentRevisionResponse.model_validate(revision)


@router.post("/{doc_id}/revert", response_model=DocumentRevisionResponse)
async def revert_document(
    owner: str,
    repo: str,
    doc_id: str,
    revert_data: DocumentRevertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revert a document to a specific revision number (creates a new revision)."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Check if document is locked
    if document.is_locked:
        locked_username = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(
            status_code=423,
            detail=f"Document is locked by {locked_username}. Unlock it first to make changes.",
        )

    # Find the target revision
    target_revision = db.query(DocumentRevision).filter(
        DocumentRevision.document_id == document.id,
        DocumentRevision.revision_number == revert_data.revision_number,
    ).first()

    if not target_revision:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Revision #{revert_data.revision_number} not found",
        )

    # Determine next revision number
    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
    ).scalar() or 0

    summary = revert_data.summary or f"Reverted to revision #{revert_data.revision_number}"

    # Create a new revision with the target revision's content
    new_revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        editor_id=current_user.id,
        title=target_revision.title,
        content_json=target_revision.content_json,
        content_html=target_revision.content_html,
        content_text=target_revision.content_text,
        summary=summary,
    )
    db.add(new_revision)
    db.flush()

    # Update document pointer
    document.current_revision_id = new_revision.id
    chunking.reindex_document(db, document)  # rebuild retrieval chunks after revert
    db.commit()
    db.refresh(new_revision)

    _schedule_doc_embedding(document.id)  # re-embed reverted content for hybrid retrieval
    _schedule_onyx_index(document.id)  # re-index reverted content into the workspace KB

    return DocumentRevisionResponse.model_validate(new_revision)


# ── Lock / Unlock endpoints ─────────────────────────────────────────────


@router.post("/{doc_id}/lock")
async def lock_document(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentLockRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lock a document to prevent edits."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    if document.is_locked:
        locked_username = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Document already locked by {locked_username}",
        )

    document.is_locked = True
    document.locked_by_id = current_user.id
    document.locked_at = func.now()
    document.lock_reason = data.reason

    # Create lock log entry
    log = DocumentLockLog(
        document_id=document.id,
        action="locked",
        user_id=current_user.id,
        reason=data.reason,
    )
    db.add(log)
    db.commit()
    db.refresh(document)

    # Emit automation event
    await event_bus.emit("document_locked", {
        "document": {"id": str(document.id), "title": document.title},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "reason": data.reason,
        "repository": {"id": str(repository.id)},
    })

    return {
        "status": "locked",
        "locked_by": current_user.username,
        "locked_at": str(document.locked_at),
    }


@router.post("/{doc_id}/unlock")
async def unlock_document(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentUnlockRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlock a document to allow edits."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    if not document.is_locked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document is not locked",
        )

    document.is_locked = False
    document.locked_by_id = None
    document.locked_at = None
    document.lock_reason = None

    # Create unlock log entry
    log = DocumentLockLog(
        document_id=document.id,
        action="unlocked",
        user_id=current_user.id,
        reason=data.reason,
    )
    db.add(log)
    db.commit()
    doc_lock_requests.clear(doc_id)  # lock is free — clear any pending edit requests

    # Emit automation event
    await event_bus.emit("document_unlocked", {
        "document": {"id": str(document.id), "title": document.title},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "reason": data.reason,
        "repository": {"id": str(repository.id)},
    })

    return {"status": "unlocked"}


# ── Lock hand-off UX (atlas #601): who holds it, request to edit, hand off ─


@router.get("/{doc_id}/lock")
async def get_lock_status(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Current edit-lock state + who's waiting (pending "request to edit" signals)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    is_holder = bool(document.is_locked and str(document.locked_by_id) == str(current_user.id))
    return {
        "is_locked": document.is_locked,
        "locked_by_id": str(document.locked_by_id) if document.locked_by_id else None,
        "locked_by_username": document.locked_by.username if (document.is_locked and document.locked_by) else None,
        "locked_at": str(document.locked_at) if document.locked_at else None,
        "lock_reason": document.lock_reason,
        "is_holder": is_holder,
        # Only the holder needs to see the queue; others just see their own request reflected.
        "requests": doc_lock_requests.list_requests(doc_id) if document.is_locked else [],
    }


@router.post("/{doc_id}/lock/request")
async def request_edit_lock(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ask the current holder to hand over the edit lock. Ephemeral signal (Redis) — the holder sees
    it on ``GET /lock``. 409 if the doc isn't locked (just edit it) or you already hold the lock."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if not document.is_locked:
        raise HTTPException(status_code=409, detail="Document is not locked — you can edit it directly.")
    if str(document.locked_by_id) == str(current_user.id):
        raise HTTPException(status_code=409, detail="You already hold the edit lock.")

    doc_lock_requests.request_edit(doc_id, user_id=str(current_user.id), name=current_user.username)
    await event_bus.emit("document_edit_requested", {
        "document": {"id": str(document.id), "title": document.title},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "holder": {"id": str(document.locked_by_id)},
        "repository": {"id": str(repository.id)},
    })
    return {"status": "requested"}


class LockHandoffRequest(BaseModel):
    user_id: Optional[str] = None
    username: Optional[str] = None


@router.post("/{doc_id}/lock/handoff")
async def handoff_edit_lock(
    owner: str,
    repo: str,
    doc_id: str,
    data: LockHandoffRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Transfer the edit lock to another user. Only the current holder may hand off (the lock is
    theirs to give); the new holder's pending request is cleared."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if not document.is_locked:
        raise HTTPException(status_code=400, detail="Document is not locked")
    if str(document.locked_by_id) != str(current_user.id):
        raise HTTPException(status_code=403, detail="Only the current lock holder can hand off the lock")

    target = None
    if data.user_id:
        target = db.query(User).filter(User.id == data.user_id).first()
    elif data.username:
        target = db.query(User).filter(User.username == data.username).first()
    if not target:
        raise HTTPException(status_code=404, detail="Target user not found")

    document.locked_by_id = target.id
    document.locked_at = func.now()
    db.add(DocumentLockLog(
        document_id=document.id, action="locked", user_id=target.id,
        reason=f"handoff from {current_user.username}",
    ))
    db.commit()
    db.refresh(document)
    doc_lock_requests.clear(doc_id, user_id=str(target.id))

    await event_bus.emit("document_lock_handed_off", {
        "document": {"id": str(document.id), "title": document.title},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "new_holder": {"id": str(target.id), "username": target.username},
        "repository": {"id": str(repository.id)},
    })
    return {"status": "handed_off", "locked_by": target.username, "locked_at": str(document.locked_at)}


@router.get("/{doc_id}/lock-history")
async def get_lock_history(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get lock/unlock history for a document."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    logs = db.query(DocumentLockLog).filter(
        DocumentLockLog.document_id == doc_id,
    ).order_by(DocumentLockLog.created_at.desc()).all()

    return [
        {
            "id": str(log.id),
            "action": log.action,
            "user": log.user.username,
            "reason": log.reason,
            "created_at": str(log.created_at),
        }
        for log in logs
    ]


# ── Review workflow endpoints ──────────────────────────────────────────


@router.post("/{doc_id}/request-review")
async def request_review(
    owner: str,
    repo: str,
    doc_id: str,
    data: RequestReviewInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Request review on a document from specific users."""
    repository = _repo_only_or_404(owner, repo, db)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Submit-for-review is an editor action (member or editor grant); viewers get 403 (#259).
    doc_access.ensure_doc_write(db, repository, document, current_user)

    # Determine current revision number
    current_revision_number = None
    if document.current_revision_id:
        revision = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id,
        ).first()
        if revision:
            current_revision_number = revision.revision_number

    document.review_status = "pending_review"

    reviews = []
    for username in data.reviewer_usernames:
        user = db.query(User).filter(User.username == username).first()
        if user:
            review = DocumentReview(
                document_id=document.id,
                issue_id=data.issue_id,
                reviewer_id=user.id,
                requested_by_id=current_user.id,
                status="pending",
                revision_number=current_revision_number,
            )
            db.add(review)
            reviews.append(review)

    db.commit()

    # Emit review event so notifications/automation fire. notify_assignment is
    # registered for "review_requested" in issues.py.
    reviewer_ids = [str(r.reviewer_id) for r in reviews]
    await event_bus.emit("review_requested", {
        "document": {"id": str(document.id), "title": document.title},
        "reviewer_ids": reviewer_ids,
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })

    return {"status": "review_requested", "reviewers": len(reviews)}


@router.post("/{doc_id}/reviews", response_model=DocumentReviewResponse)
async def submit_review(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Submit a review for a document. Human-only: the review decision is the accountable act, so an
    agent key gets a clear 403 (not a 401) and can read/route reviews but never decide them."""
    _require_human(current_user)
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Check if this user already has a pending review and update it
    existing_review = db.query(DocumentReview).filter(
        DocumentReview.document_id == document.id,
        DocumentReview.reviewer_id == current_user.id,
        DocumentReview.status == "pending",
    ).first()

    if existing_review:
        existing_review.status = data.status
        existing_review.body = data.body
        if data.revision_number is not None:
            existing_review.revision_number = data.revision_number
        review = existing_review
    else:
        review = DocumentReview(
            document_id=document.id,
            issue_id=data.issue_id,
            reviewer_id=current_user.id,
            status=data.status,
            body=data.body,
            revision_number=data.revision_number,
        )
        db.add(review)

    # Update document review_status based on all reviews
    if data.status == "approved":
        pending = db.query(DocumentReview).filter(
            DocumentReview.document_id == document.id,
            DocumentReview.status == "pending",
        ).count()
        # Exclude the one we just updated if it was pending
        if existing_review:
            pending = max(0, pending)
        if pending == 0:
            document.review_status = "approved"
        else:
            document.review_status = "partially_approved"
    elif data.status == "changes_requested":
        document.review_status = "changes_requested"

    db.commit()
    db.refresh(review)

    return DocumentReviewResponse(
        id=review.id,
        document_id=review.document_id,
        issue_id=review.issue_id,
        reviewer_id=review.reviewer_id,
        reviewer_username=current_user.username,
        status=str(review.status.value) if hasattr(review.status, "value") else str(review.status),
        body=review.body,
        revision_number=review.revision_number,
        created_at=review.created_at,
        updated_at=review.updated_at,
        comments=[],
    )


@router.get("/{doc_id}/reviews")
async def list_reviews(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List all reviews for a document."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    reviews = db.query(DocumentReview).filter(
        DocumentReview.document_id == doc_id,
    ).order_by(DocumentReview.created_at.desc()).all()

    return [
        {
            "id": str(r.id),
            "document_id": str(r.document_id),
            "issue_id": str(r.issue_id) if r.issue_id else None,
            "reviewer_id": str(r.reviewer_id),
            "reviewer_username": r.reviewer.username,
            "status": str(r.status.value) if hasattr(r.status, "value") else str(r.status),
            "body": r.body,
            "revision_number": r.revision_number,
            "created_at": str(r.created_at),
            "updated_at": str(r.updated_at),
            "comments": [
                {
                    "id": str(c.id),
                    "body": c.body,
                    "section_ref": c.section_ref,
                    "author_username": c.author.username,
                    "resolved": c.resolved,
                    "resolved_by_username": c.resolver.username if c.resolver else None,
                    "resolved_at": str(c.resolved_at) if c.resolved_at else None,
                    "created_at": str(c.created_at),
                }
                for c in r.comments
            ],
        }
        for r in reviews
    ]


def _in_open_threads(comments: list, open_ids: set) -> list:
    """The comments that are an open thread or a reply in one (input order kept)."""
    return [c for c in comments
            if str(c.id) in open_ids or (c.parent_comment_id and str(c.parent_comment_id) in open_ids)]


def _reactions_map(db: Session, comment_ids: list, user_id) -> dict:
    """``{comment_id: {emoji: {count, mine}}}`` for a set of comments (batch — no N+1)."""
    if not comment_ids:
        return {}
    out: dict = {}
    for r in db.query(DocumentCommentReaction).filter(
            DocumentCommentReaction.comment_id.in_(comment_ids)).all():
        bucket = out.setdefault(str(r.comment_id), {}).setdefault(r.emoji, {"count": 0, "mine": False})
        bucket["count"] += 1
        if str(r.user_id) == str(user_id):
            bucket["mine"] = True
    return out


@router.post("/{doc_id}/comments")
async def add_document_comment(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentCommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Add a comment on a document (optionally tied to a review and section). Agents can call this
    with their API key (the ros MCP ``add_document_comment`` tool) to answer a reviewer's thread."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    if data.parent_comment_id is not None:
        parent = db.query(DocumentComment).filter(
            DocumentComment.id == data.parent_comment_id,
            DocumentComment.document_id == doc_id,
        ).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent comment not found on this document")

    comment = DocumentComment(
        document_id=doc_id,
        review_id=data.review_id,
        author_id=current_user.id,
        body=data.body,
        section_ref=data.section_ref,
        line_start=data.line_start,
        line_end=data.line_end,
        anchor_text=data.anchor_text,
        revision_number=data.revision_number,
        parent_comment_id=data.parent_comment_id,
        pending=data.pending,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)

    # @mentions in the document comment. A pending (unsubmitted review) comment notifies nobody yet;
    # its mentions are synced when the review is submitted.
    if not comment.pending:
        mentions.sync_mentions_safe(
            db, source_type="doc_comment", source_id=comment.id,
            text=comment.body, author_id=current_user.id, repository=repository,
        )
    # Link any uploaded attachments to this comment.
    attachments.link_attachments_safe(
        db, source_type="doc_comment", source_id=comment.id,
        attachment_ids=data.attachment_ids, repository=repository,
    )

    return {
        "id": str(comment.id),
        "body": comment.body,
        "section_ref": comment.section_ref,
        "line_start": comment.line_start,
        "line_end": comment.line_end,
        "anchor_text": comment.anchor_text,
        "author_username": current_user.username,
        "resolved": comment.resolved,
        "resolved_by_username": None,
        "resolved_at": None,
        "revision_number": comment.revision_number,
        "parent_comment_id": str(comment.parent_comment_id) if comment.parent_comment_id else None,
        "pending": comment.pending,
        "batch_id": None,
        "submitted_at": None,
        "reactions": {},
        "created_at": str(comment.created_at),
        "attachments": attachments.serialized_for(db, "doc_comment", comment.id, owner, repo),
    }


@router.post("/{doc_id}/comments/submit-review")
async def submit_document_comment_review(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentReviewBatchSubmit,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Submit the caller's pending comments on this document as ONE review (batch review): they
    become visible to everyone, share a ``batch_id`` and notify their @mentions. An optional
    ``summary`` is posted as a document-level comment in the same batch. An agent fetches the batch
    with the ros MCP ``get_document_review`` tool and applies it in one revision. 400 if there is
    nothing pending and no summary."""
    from ..services.comment_threads import submit_review_batch
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    try:
        batch_id, comments = submit_review_batch(
            db, document, current_user, summary=data.summary, revision_number=data.revision_number)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()
    for c in comments:
        mentions.sync_mentions_safe(
            db, source_type="doc_comment", source_id=c.id,
            text=c.body, author_id=current_user.id, repository=repository,
        )
    # Agents waiting on this document (ros MCP ``wait_for_document_review``) poll for the batch; this
    # event lets an automation (e.g. a webhook to an agent runner) react to it as well.
    await event_bus.emit("document_review_submitted", {
        "document": {"id": str(document.id), "title": document.title},
        "review": {"batch_id": str(batch_id), "count": len(comments)},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })
    return {"batch_id": str(batch_id), "count": len(comments), "comment_ids": [str(c.id) for c in comments]}


@router.get("/{doc_id}/comments")
async def list_document_comments(
    owner: str,
    repo: str,
    doc_id: str,
    open_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List all comments on a document.

    ``open_only=true`` keeps only the threads that block approval (the same rule as the approval
    gate, services/comment_threads) plus their replies, so an agent sees exactly what's left to answer."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    from ..services.comment_threads import visible_to
    comments = visible_to(db.query(DocumentComment).filter(
        DocumentComment.document_id == doc_id,
    ), current_user).order_by(DocumentComment.created_at).all()
    if open_only:
        from ..services.comment_threads import open_thread_ids
        comments = _in_open_threads(comments, open_thread_ids(db, document))

    reactions = _reactions_map(db, [c.id for c in comments], current_user.id)

    return [
        {
            "id": str(c.id),
            "document_id": str(c.document_id),
            "review_id": str(c.review_id) if c.review_id else None,
            "author_id": str(c.author_id),
            "body": c.body,
            "section_ref": c.section_ref,
            "line_start": c.line_start,
            "line_end": c.line_end,
            "anchor_text": c.anchor_text,
            "author_username": c.author.username,
            "resolved": c.resolved,
            "resolved_by_username": c.resolver.username if c.resolver else None,
            "resolved_at": str(c.resolved_at) if c.resolved_at else None,
            "revision_number": c.revision_number,
            "parent_comment_id": str(c.parent_comment_id) if c.parent_comment_id else None,
            "pending": bool(c.pending),
            "batch_id": str(c.batch_id) if c.batch_id else None,
            "submitted_at": c.submitted_at.isoformat() if c.submitted_at else None,
            "reactions": reactions.get(str(c.id), {}),
            "created_at": str(c.created_at),
            "attachments": attachments.serialized_for(db, "doc_comment", c.id, owner, repo),
        }
        for c in comments
    ]


@router.patch("/{doc_id}/comments/{comment_id}/resolve")
async def resolve_comment(
    owner: str,
    repo: str,
    doc_id: str,
    comment_id: str,
    resolved: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Toggle resolved status of a document comment, or set it with ``?resolved=true|false`` (safe
    to retry — the ros MCP ``resolve_document_comment`` tool always sets it)."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    comment = db.query(DocumentComment).filter(
        DocumentComment.id == comment_id,
        DocumentComment.document_id == doc_id,
    ).first()

    if not comment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Comment not found",
        )

    apply_resolved(comment, resolved, current_user)
    db.commit()
    db.refresh(comment)

    return {
        "resolved": comment.resolved,
        "resolved_by_username": comment.resolver.username if comment.resolver else None,
        "resolved_at": str(comment.resolved_at) if comment.resolved_at else None,
    }


class ReactionBody(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=16)


@router.post("/{doc_id}/comments/{comment_id}/reactions")
async def toggle_comment_reaction(
    owner: str,
    repo: str,
    doc_id: str,
    comment_id: str,
    data: ReactionBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle an emoji reaction on a comment (add if absent, remove if present). Any reader of the
    doc may react. Returns the comment's aggregated reactions ``{emoji: {count, mine}}``."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    comment = db.query(DocumentComment).filter(
        DocumentComment.id == comment_id, DocumentComment.document_id == doc_id,
    ).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    existing = db.query(DocumentCommentReaction).filter(
        DocumentCommentReaction.comment_id == comment_id,
        DocumentCommentReaction.user_id == current_user.id,
        DocumentCommentReaction.emoji == data.emoji,
    ).first()
    if existing:
        db.delete(existing)
    else:
        db.add(DocumentCommentReaction(comment_id=comment.id, user_id=current_user.id, emoji=data.emoji))
    db.commit()
    return {"comment_id": comment_id, "reactions": _reactions_map(db, [comment.id], current_user.id).get(comment_id, {})}


# ── Suggestions (track-changes for PRDs, atlas #600) ──────────────────────


def _locate_block(anchor: Optional[str], lines: list) -> Optional[tuple]:
    """Re-locate an anchored span by exact line-block match against the current content — the same
    text-quote re-anchoring the comments view uses (#254). Returns a 0-based ``(start, end_exclusive)``
    slice, or None when the quoted text no longer appears (the suggestion is then "outdated")."""
    if not anchor:
        return None
    needle = anchor.split("\n")
    for i in range(0, len(lines) - len(needle) + 1):
        if lines[i:i + len(needle)] == needle:
            return (i, i + len(needle))
    return None


def _suggestion_dict(s: DocumentSuggestion) -> dict:
    return {
        "id": str(s.id),
        "document_id": str(s.document_id),
        "author_id": str(s.author_id),
        "author_username": s.author.username if s.author else None,
        "status": s.status,
        "line_start": s.line_start,
        "line_end": s.line_end,
        "anchor_text": s.anchor_text,
        "proposed_text": s.proposed_text,
        "note": s.note,
        "revision_number": s.revision_number,
        "resolved_by_username": s.resolver.username if s.resolver else None,
        "resolved_at": str(s.resolved_at) if s.resolved_at else None,
        "applied_revision_number": s.applied_revision_number,
        "created_at": str(s.created_at),
    }


@router.post("/{doc_id}/suggestions")
async def create_document_suggestion(
    owner: str,
    repo: str,
    doc_id: str,
    data: DocumentSuggestionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Propose a track-changes edit to an anchored span (atlas #600). Any collaborator with doc access
    may propose; it stays ``pending`` until a human editor accepts or rejects it."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    s = DocumentSuggestion(
        document_id=doc_id,
        author_id=current_user.id,
        proposed_text=data.proposed_text,
        line_start=data.line_start,
        line_end=data.line_end,
        anchor_text=data.anchor_text,
        note=data.note,
        revision_number=data.revision_number,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _suggestion_dict(s)


@router.get("/{doc_id}/suggestions")
async def list_document_suggestions(
    owner: str,
    repo: str,
    doc_id: str,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List a document's suggestions (newest first). ``status_filter`` = pending|accepted|rejected."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    q = db.query(DocumentSuggestion).filter(DocumentSuggestion.document_id == doc_id)
    if status_filter:
        q = q.filter(DocumentSuggestion.status == status_filter)
    return [_suggestion_dict(s) for s in q.order_by(DocumentSuggestion.created_at.desc()).all()]


@router.post("/{doc_id}/suggestions/{suggestion_id}/accept")
async def accept_document_suggestion(
    owner: str,
    repo: str,
    doc_id: str,
    suggestion_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Accept a suggestion — splice ``proposed_text`` over its anchored span and commit a new revision.
    Human-gated (accountability sits with humans): applying a collaborator's edit releases work into
    the doc, so only a human editor may do it."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _require_human(current_user)

    if document.is_locked:
        who = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(status_code=423, detail=f"Document is locked by {who}. Unlock it first.")

    s = db.query(DocumentSuggestion).filter(
        DocumentSuggestion.id == suggestion_id, DocumentSuggestion.document_id == doc_id,
    ).first()
    if not s:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if s.status != "pending":
        raise HTTPException(status_code=409, detail=f"Suggestion already {s.status}")

    cur = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.current_revision_id
    ).first()
    base_md = (cur.content_text if cur else "") or ""
    lines = base_md.split("\n")

    # Re-locate the span by its verbatim quote (line numbers drift). Refuse to apply if it no longer
    # matches — the underlying text changed and blindly splicing would corrupt the doc.
    at = _locate_block(s.anchor_text, lines)
    if at is None:
        raise HTTPException(
            status_code=409,
            detail="Suggestion is outdated — the original text no longer appears in the current revision.",
        )
    start, end = at
    new_lines = lines[:start] + (s.proposed_text.split("\n") if s.proposed_text != "" else []) + lines[end:]
    new_md = "\n".join(new_lines)

    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
    ).scalar() or 0
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        editor_id=current_user.id,
        title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": new_md},
        content_html=new_md,
        content_text=new_md,
        summary=f"Accepted suggestion by {s.author.username if s.author else 'collaborator'}",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    s.status = "accepted"
    s.resolved_by_id = current_user.id
    s.resolved_at = func.now()
    s.applied_revision_number = revision.revision_number
    chunking.reindex_document(db, document)
    db.commit()
    db.refresh(s)
    db.refresh(revision)

    _schedule_spec_extraction(document.id)
    _schedule_spec_scoring(document.id)
    _schedule_spec_structure(document.id)
    _schedule_doc_embedding(document.id)
    _schedule_onyx_index(document.id)
    await event_bus.emit("document_revised", {
        "document": {"id": str(document.id), "title": document.title},
        "revision": {"id": str(revision.id), "number": revision.revision_number, "summary": revision.summary},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })
    return _suggestion_dict(s)


@router.post("/{doc_id}/suggestions/{suggestion_id}/reject")
async def reject_document_suggestion(
    owner: str,
    repo: str,
    doc_id: str,
    suggestion_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reject a suggestion (no doc change). Human-gated: dispositioning a collaborator's proposal is
    an accountability decision, like request-changes on a spec."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)
    _require_human(current_user)

    s = db.query(DocumentSuggestion).filter(
        DocumentSuggestion.id == suggestion_id, DocumentSuggestion.document_id == doc_id,
    ).first()
    if not s:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if s.status != "pending":
        raise HTTPException(status_code=409, detail=f"Suggestion already {s.status}")

    s.status = "rejected"
    s.resolved_by_id = current_user.id
    s.resolved_at = func.now()
    db.commit()
    db.refresh(s)
    return _suggestion_dict(s)


# ── Spec Sections ────────────────────────────────────────────────────────


@router.get("/{doc_id}/pull-requests")
async def list_document_pull_requests(
    owner: str,
    repo: str,
    doc_id: str,
    revision: Optional[int] = Query(None, description="Filter to PRs stamped against this spec revision number"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """PRs recorded against this spec (atlas #180). Each PR is stamped at link time with the
    spec revision it was built against; ``?revision=N`` narrows to a single revision. Each
    item carries ``spec_revision_number`` and ``spec_is_stale`` (the doc has advanced past it)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    query = db.query(LinkedPullRequest).filter(LinkedPullRequest.spec_document_id == doc_id)
    if revision is not None:
        rev = db.query(DocumentRevision.id).filter(
            DocumentRevision.document_id == doc_id,
            DocumentRevision.revision_number == revision,
        ).first()
        if not rev:
            return {"items": [], "total": 0}
        query = query.filter(LinkedPullRequest.spec_revision_id == rev[0])

    prs = query.order_by(LinkedPullRequest.created_at.desc()).all()

    # Revision-number lookup for this doc (small: revisions-per-doc), + current revision for staleness.
    rev_numbers = dict(
        db.query(DocumentRevision.id, DocumentRevision.revision_number)
        .filter(DocumentRevision.document_id == doc_id).all()
    )
    current_rev = document.current_revision_id
    items = [
        {
            "id": str(pr.id),
            "issue_id": str(pr.issue_id),
            "github_pr_number": pr.github_pr_number,
            "github_pr_url": pr.github_pr_url,
            "title": pr.title,
            "state": pr.state,
            "spec_document_id": str(pr.spec_document_id) if pr.spec_document_id else None,
            "spec_revision_id": str(pr.spec_revision_id) if pr.spec_revision_id else None,
            "spec_revision_number": rev_numbers.get(pr.spec_revision_id),
            "spec_is_stale": (pr.spec_revision_id != current_rev) if (pr.spec_revision_id and current_rev) else None,
            "created_at": str(pr.created_at) if pr.created_at else None,
        }
        for pr in prs
    ]
    return {"items": items, "total": len(items)}


@router.get("/{doc_id}/sections")
async def list_sections(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all sections of a spec document."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)

    sections = db.query(SpecSection).filter(
        SpecSection.document_id == doc_id,
    ).order_by(SpecSection.position).all()

    # Map each section's linked issue UUID -> its human-facing number so the UI can
    # render "#42" (the editor reads `issue_number`, not the raw `linked_issue_id`).
    linked_issue_ids = [s.linked_issue_id for s in sections if s.linked_issue_id]
    issue_numbers: dict = {}
    if linked_issue_ids:
        for iid, num in db.query(Issue.id, Issue.number).filter(
            Issue.id.in_(linked_issue_ids)
        ).all():
            issue_numbers[iid] = num

    result = []
    for sec in sections:
        comments = db.query(DocumentComment).filter(
            DocumentComment.document_id == doc_id,
            DocumentComment.section_ref == sec.title,
            DocumentComment.resolved == False,
        ).all()

        criteria = db.query(AcceptanceCriterion).filter(
            AcceptanceCriterion.section_id == sec.id,
        ).order_by(AcceptanceCriterion.position).all()

        result.append({
            "id": str(sec.id),
            "title": sec.title,
            "content": sec.content,
            "position": sec.position,
            "status": sec.status,
            "assigned_agent": sec.assigned_agent,
            "linked_issue_id": str(sec.linked_issue_id) if sec.linked_issue_id else None,
            "issue_number": issue_numbers.get(sec.linked_issue_id),
            "linked_pr_url": sec.linked_pr_url,
            "feedback": [
                {"from": c.author.username, "comment": c.body, "resolved": c.resolved}
                for c in comments
            ],
            "acceptance_criteria": [
                {
                    "id": str(ac.id),
                    "description": ac.description,
                    "category": ac.category.value if hasattr(ac.category, "value") else str(ac.category),
                    "status": ac.status.value if hasattr(ac.status, "value") else str(ac.status),
                    "evidence": ac.evidence,
                    "position": ac.position,
                }
                for ac in criteria
            ],
            "created_at": str(sec.created_at),
            "updated_at": str(sec.updated_at),
        })
    return result


def _ensure_document_unlocked(document: Document) -> None:
    """Raise 423 if the parent spec document is locked.

    A locked spec (agent_ready / in_progress, is_locked=True) has its STRUCTURE
    frozen: humans have approved it and an agent may be working against it, so the
    set of sections and acceptance criteria must not change underneath the agent.
    Mirrors the revise/revert guard at create_revision / revert_document.

    Note: AC *status* updates (set_acceptance_criterion_status) are deliberately
    NOT gated by this — see that endpoint for rationale (the agent must be able to
    record AC met/evidence while the locked spec is in progress in order to satisfy
    the close gate).
    """
    if document.is_locked:
        locked_username = document.locked_by.username if document.locked_by else "unknown"
        raise HTTPException(
            status_code=423,
            detail=f"Document is locked by {locked_username}. Unlock it first to make changes.",
        )


@router.post("/{doc_id}/sections")
async def create_section(
    owner: str,
    repo: str,
    doc_id: str,
    data: SpecSectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a section to a spec document."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Locked spec = frozen structure: no new sections.
    _ensure_document_unlocked(document)

    section = SpecSection(
        document_id=doc_id,
        title=data.title,
        content=data.content,
        position=data.position,
        assigned_agent=data.assigned_agent,
    )
    db.add(section)
    db.commit()
    db.refresh(section)
    return {"id": str(section.id), "title": section.title, "status": section.status}


@router.post("/{doc_id}/adr-section")
async def add_adr_section(
    owner: str,
    repo: str,
    doc_id: str,
    data: ADRSectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add an inline Architecture Decision Record as a numbered section (ADR-1, ADR-2, …).

    Deliberately NOT lock-gated: an architecture decision can be taken AFTER a spec is locked, and
    an ADR is append-only/additive — it records a new decision without mutating the frozen structure
    of the existing spec (same spirit as recording AC status on a locked spec). Write access is
    still required. Numbering is server-authoritative (max existing ADR-N + 1)."""
    import re
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    doc_access.ensure_doc_write(db, repository, document, current_user)

    existing = db.query(SpecSection).filter(SpecSection.document_id == doc_id).all()
    nums = []
    for s in existing:
        m = re.match(r"ADR-(\d+)\b", (s.title or "").strip(), re.IGNORECASE)
        if m:
            nums.append(int(m.group(1)))
    n = (max(nums) + 1) if nums else 1
    position = max((s.position or 0 for s in existing), default=-1) + 1

    def _f(v):
        return (v or "").strip()

    content = (
        f"**Status:** {_f(data.status) or 'Proposed'}\n\n"
        f"**Context:** {_f(data.context)}\n\n"
        f"**Decision:** {_f(data.decision)}\n\n"
        f"**Consequences:** {_f(data.consequences)}\n\n"
        f"**Alternatives Considered:** {_f(data.alternatives)}"
    )
    section = SpecSection(
        document_id=doc_id,
        title=f"ADR-{n}: {data.title.strip()}",
        content=content,
        position=position,
    )
    db.add(section)
    db.commit()
    db.refresh(section)
    return {"id": str(section.id), "title": section.title, "adr_number": n, "status": section.status}


@router.patch("/{doc_id}/sections/{section_id}")
async def update_section(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    data: SpecSectionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update a spec section (status, content, assignment, linked issue/PR)."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    section = db.query(SpecSection).filter(
        SpecSection.id == section_id,
        SpecSection.document_id == doc_id,
    ).first()

    if not section:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Section not found",
        )

    # Locked spec = frozen structure: section may not be mutated.
    document = db.query(Document).filter(Document.id == section.document_id).first()
    if document:
        _ensure_document_unlocked(document)

    update_data = data.model_dump(exclude_unset=True)
    # Agents may restructure (title/content/position…) only while the spec is unapproved; a
    # status-only change is progress tracking, which agents already do via update_section_status.
    if document and set(update_data) - {"status"}:
        _agent_may_edit(document, current_user)

    # Validate status if being updated
    valid_statuses = ["not_started", "in_progress", "implemented", "reviewed"]
    if "status" in update_data and update_data["status"] not in valid_statuses:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status. Must be one of: {valid_statuses}",
        )

    for field, value in update_data.items():
        setattr(section, field, value)

    db.commit()
    db.refresh(section)
    return {"id": str(section.id), "title": section.title, "status": section.status}


@router.delete("/{doc_id}/sections/{section_id}")
async def delete_section(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Delete a spec section."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    section = db.query(SpecSection).filter(
        SpecSection.id == section_id,
        SpecSection.document_id == doc_id,
    ).first()

    if not section:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Section not found",
        )

    # Locked spec = frozen structure: section may not be deleted.
    document = db.query(Document).filter(Document.id == section.document_id).first()
    if document:
        _ensure_document_unlocked(document)
        _agent_may_edit(document, current_user)

    db.delete(section)
    db.commit()
    return {"status": "deleted"}


def _build_issue_body(doc: Document, section: SpecSection) -> str:
    """Issue body for a generated issue: the full spec section plus its acceptance
    criteria as a checklist, so the agent picking up the work carries the ACs the
    close gate will later enforce (not a 500-char snippet with the ACs dropped)."""
    parts = [
        f"Implement as specified in: {doc.title}",
        "",
        "## Spec Section",
        "",
        section.content or "",
    ]
    criteria = list(section.acceptance_criteria)
    if criteria:
        parts += ["", "## Acceptance Criteria", ""]
        for ac in criteria:
            cat = ac.category.value if hasattr(ac.category, "value") else str(ac.category)
            parts.append(f"- [ ] [{cat}] {ac.description}")
    return "\n".join(parts)


@router.post("/{doc_id}/generate-issues")
async def generate_issues_from_spec(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate issues from spec sections. Creates one issue per section and links them."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    doc = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()

    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    sections = db.query(SpecSection).filter(
        SpecSection.document_id == doc_id,
        SpecSection.linked_issue_id == None,  # Only for sections without issues
    ).order_by(SpecSection.position).all()

    if not sections:
        return {"issues_created": 0, "created": 0, "issues": [], "message": "No unlinked sections found"}

    # Next issue number — atomically allocated per repo (serialized advisory lock, atlas #420).
    from ..services.issue_numbering import allocate_issue_number
    next_number = allocate_issue_number(db, repository.id)

    created = []
    for i, section in enumerate(sections):
        db.add(issue := Issue(
            repository_id=repository.id,
            number=next_number + i,
            title=f"{section.title}",
            body=_build_issue_body(doc, section),
            state="open",
            priority="normal",
            author_id=current_user.id,
        ))
        db.flush()

        # Link issue to section
        section.linked_issue_id = issue.id

        # Link issue to document
        db.execute(issue_document_table.insert().values(
            issue_id=issue.id, document_id=doc.id,
        ))

        created.append({
            "number": issue.number,
            "title": issue.title,
            "section_id": str(section.id),
        })

    db.commit()
    # 'issues_created' matches the frontend contract; 'created' kept for compatibility.
    return {"issues_created": len(created), "created": len(created), "issues": created}


# ── Acceptance Criteria CRUD ─────────────────────────────────────────────


def _get_section_or_404(doc_id: str, section_id: str, db: Session) -> SpecSection:
    """Get a spec section and verify it belongs to the document."""
    section = db.query(SpecSection).filter(
        SpecSection.id == section_id,
        SpecSection.document_id == doc_id,
    ).first()
    if not section:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")
    return section


@router.get("/{doc_id}/sections/{section_id}/acceptance-criteria", response_model=list[AcceptanceCriterionResponse])
async def list_acceptance_criteria(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all acceptance criteria for a spec section."""
    get_repository_or_404(owner, repo, db, current_user)
    _get_section_or_404(doc_id, section_id, db)

    criteria = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.section_id == section_id,
    ).order_by(AcceptanceCriterion.position).all()

    return [AcceptanceCriterionResponse.model_validate(ac) for ac in criteria]


@router.post("/{doc_id}/sections/{section_id}/acceptance-criteria", response_model=AcceptanceCriterionResponse, status_code=status.HTTP_201_CREATED)
async def create_acceptance_criterion(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    data: AcceptanceCriterionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add an acceptance criterion to a spec section."""
    get_repository_or_404(owner, repo, db, current_user)
    section = _get_section_or_404(doc_id, section_id, db)

    # Locked spec = frozen structure: no new acceptance criteria.
    document = db.query(Document).filter(Document.id == section.document_id).first()
    if document:
        _ensure_document_unlocked(document)

    valid_categories = ("functional", "performance", "security", "ux")
    if data.category not in valid_categories:
        raise HTTPException(status_code=422, detail=f"Invalid category. Must be one of: {valid_categories}")

    ac = AcceptanceCriterion(
        section_id=section_id,
        ref=next_ac_ref(db, section.document_id),
        description=data.description,
        category=data.category,
        position=data.position,
        verification_method=data.verification_method,
    )
    db.add(ac)
    db.commit()
    db.refresh(ac)
    return AcceptanceCriterionResponse.model_validate(ac)


@router.patch("/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}", response_model=AcceptanceCriterionResponse)
async def update_acceptance_criterion(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    ac_id: str,
    data: AcceptanceCriterionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update an acceptance criterion's description, category, or position."""
    get_repository_or_404(owner, repo, db, current_user)
    section = _get_section_or_404(doc_id, section_id, db)

    # Locked spec = frozen structure: AC text/category/position may not change.
    document = db.query(Document).filter(Document.id == section.document_id).first()
    if document:
        _ensure_document_unlocked(document)
        _agent_may_edit(document, current_user)

    ac = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.id == ac_id,
        AcceptanceCriterion.section_id == section_id,
    ).first()
    if not ac:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acceptance criterion not found")

    update_dict = data.model_dump(exclude_unset=True)
    for key, value in update_dict.items():
        setattr(ac, key, value)

    db.commit()
    db.refresh(ac)
    return AcceptanceCriterionResponse.model_validate(ac)


@router.post("/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}/status", response_model=AcceptanceCriterionResponse)
async def set_acceptance_criterion_status(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    ac_id: str,
    data: AcceptanceCriterionSetStatus,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set AC status. Evidence is required for 'met' and 'waived'.
    Only humans can set 'waived' status.

    Intentionally NOT lock-gated. Locking freezes the spec STRUCTURE (sections and
    the set/text of acceptance criteria), but a locked spec is exactly one that is
    agent_ready / in_progress — the state in which an agent is actively doing the
    work. Marking ACs 'met' (with evidence) or 'waived' is how progress is recorded,
    and the close gate (has_acceptance_criteria / all-ACs-met) depends on it. Gating
    this endpoint on is_locked would make every locked spec impossible to close.
    So: structure frozen (create/update/delete blocked above), verification allowed.
    """
    get_repository_or_404(owner, repo, db, current_user)
    _get_section_or_404(doc_id, section_id, db)

    ac = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.id == ac_id,
        AcceptanceCriterion.section_id == section_id,
    ).first()
    if not ac:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acceptance criterion not found")

    valid_statuses = ("not_met", "met", "waived")
    if data.status not in valid_statuses:
        raise HTTPException(status_code=422, detail=f"Invalid status. Must be one of: {valid_statuses}")

    # Waived requires a human (non-agent user)
    if data.status == "waived" and acts_as_agent(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only humans can waive acceptance criteria")

    ac.status = data.status
    ac.evidence = data.evidence
    ac.verified_by = current_user.id
    db.commit()
    db.refresh(ac)
    return AcceptanceCriterionResponse.model_validate(ac)


@router.post("/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}/link-issue", response_model=AcceptanceCriterionResponse)
async def link_acceptance_criterion_issue(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    ac_id: str,
    data: AcceptanceCriterionLinkIssue,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Attribute a single AC to a specific implementing issue, overriding the section's
    linked issue for this clause only. ``issue_id=None`` clears it (inherit the section).

    Deliberately NOT lock-gated: attributing which issue implements a clause is planning
    metadata that's most useful WHILE the work is in flight (the locked state). It touches
    no spec structure — the AC's text/set is unchanged — so the structure-freeze that
    locking enforces does not apply. Like setting AC status, it's allowed on a locked spec.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)
    _get_section_or_404(doc_id, section_id, db)

    ac = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.id == ac_id,
        AcceptanceCriterion.section_id == section_id,
    ).first()
    if not ac:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acceptance criterion not found")

    if data.issue_id is not None:
        issue = db.query(Issue).filter(
            Issue.id == data.issue_id,
            Issue.repository_id == repository.id,
        ).first()
        if not issue:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found in this repository")
        ac.linked_issue_id = issue.id
    else:
        ac.linked_issue_id = None

    db.commit()
    db.refresh(ac)
    return AcceptanceCriterionResponse.model_validate(ac)


@router.delete("/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_acceptance_criterion(
    owner: str,
    repo: str,
    doc_id: str,
    section_id: str,
    ac_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an acceptance criterion."""
    get_repository_or_404(owner, repo, db, current_user)
    section = _get_section_or_404(doc_id, section_id, db)

    # Locked spec = frozen structure: AC may not be deleted.
    document = db.query(Document).filter(Document.id == section.document_id).first()
    if document:
        _ensure_document_unlocked(document)

    ac = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.id == ac_id,
        AcceptanceCriterion.section_id == section_id,
    ).first()
    if not ac:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acceptance criterion not found")

    db.delete(ac)
    db.commit()


# ──────────────────────────────────────────────────────────────────────────
# Test-case specs (plan §9): agent-drafted, human-ratified verification plan.
# ──────────────────────────────────────────────────────────────────────────

@router.get("/{doc_id}/test-case-specs", response_model=list[TestCaseSpecResponse])
async def list_test_case_specs(
    owner: str,
    repo: str,
    doc_id: str,
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(proposed|confirmed|rejected)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List the extracted test-case specs for a document (plan §9.5)."""
    get_repository_or_404(owner, repo, db, current_user)
    q = db.query(TestCaseSpec).filter(TestCaseSpec.document_id == doc_id)
    if status_filter:
        q = q.filter(TestCaseSpec.status == status_filter)
    specs = q.order_by(TestCaseSpec.created_at.asc()).all()
    return [TestCaseSpecResponse.model_validate(s) for s in specs]


@router.patch("/{doc_id}/test-case-specs/{spec_id}", response_model=TestCaseSpecResponse)
async def update_test_case_spec_status(
    owner: str,
    repo: str,
    doc_id: str,
    spec_id: str,
    data: TestCaseSpecStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Confirm / reject an extracted test-case spec, or bind it to an implemented
    test. The proposed→confirmed/rejected transition is HUMAN-OWNED (plan §9): the
    agent only ever drafts in 'proposed'."""
    get_repository_or_404(owner, repo, db, current_user)
    if data.status in ("confirmed", "rejected"):
        _require_human(current_user)

    spec = db.query(TestCaseSpec).filter(
        TestCaseSpec.id == spec_id,
        TestCaseSpec.document_id == doc_id,
    ).first()
    if not spec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test-case spec not found")

    spec.status = data.status
    if data.bound_test_identifier is not None:
        spec.bound_test_identifier = data.bound_test_identifier
    db.commit()
    db.refresh(spec)
    return TestCaseSpecResponse.model_validate(spec)


# ──────────────────────────────────────────────────────────────────────────
# Spec Gate & Lock (F13): human-owned spec readiness lifecycle.
# draft → in_review → (needs_rework ⇄ draft) → agent_ready[LOCKED] → in_progress → done
# Gates whether an agent may claim the spec (enforced in agent.claim_issue).
# See docs/spec-gate-and-lock-plan.md.
# ──────────────────────────────────────────────────────────────────────────


class SpecSubmitRequest(BaseModel):
    reviewer_id: Optional[str] = None  # optional: assign an engineer reviewer


class SpecRejectRequest(BaseModel):
    reason: Optional[str] = None


def _get_spec_or_404(repository: Repository, doc_id: str, db: Session) -> Document:
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


def _guard_readiness(document: Document, to_state: str) -> None:
    """Reject transitions that aren't allowed from the spec's current readiness."""
    cur = document.readiness or "draft"
    allowed = SPEC_READINESS_TRANSITIONS.get(cur, set())
    if to_state not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot move spec from '{cur}' to '{to_state}'. Allowed: {sorted(allowed)}",
        )


def _require_engineer(document: Document, repository: Repository, owner: str,
                      current_user: User, db: Session) -> None:
    """Engineer-gated actions (approve / request_changes): the repo owner, an
    owner/admin role on the repo, OR the assigned reviewer on this document."""
    if repository.owner_id == current_user.id:
        return
    roles = get_user_roles(current_user.username, owner)
    if any(r in ("owner", "admin") for r in roles):
        return
    pending = db.query(DocumentReview).filter(
        DocumentReview.document_id == document.id,
        DocumentReview.reviewer_id == current_user.id,
        DocumentReview.status == ReviewStatus.PENDING,
    ).first()
    if pending:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only an engineer (owner/admin) or the assigned reviewer can perform this action",
    )


def _require_human(current_user: User) -> None:
    """Accountability gate: agents and humans work hand in hand, but the sign-off
    that releases work downstream (approve / request changes) must be a human.
    Agents collaborate on the spec; they never own its accountability."""
    if acts_as_agent(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accountability action: only a human can approve or request changes on a spec",
        )


def _sections_missing_ac(document: Document, db: Session):
    """Return None if the spec has no sections, else a list of *requirement* section titles that
    have zero acceptance criteria (empty list = the bar is satisfied). A section is exempt if it's
    narrative/prose (``is_prose_section``) OR the document type's structure template marks it
    OPTIONAL (atlas #372) — so prose + explicitly-optional sections never block submission."""
    import re as _re
    from ..services.spec_body_parse import is_prose_section
    from ..services import document_template as _dt
    sections = db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    if not sections:
        return None
    slug = document.category.slug if getattr(document, "category", None) else None
    all_titles, required_titles = _dt.template_title_sets(
        db, slug, getattr(document, "repository", None))
    missing = []
    for s in sections:
        if is_prose_section(s.title):
            continue
        n = _re.sub(r"\s+", " ", (s.title or "").strip().lower())
        if n in all_titles and n not in required_titles:   # explicitly optional in the type's template
            continue
        if db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id == s.id).count() == 0:
            missing.append(s.title)
    return missing


def _enforce_ac_bar(document: Document, db: Session) -> None:
    missing = _sections_missing_ac(document, db)
    if missing is None:
        raise HTTPException(
            status_code=422,
            detail="Spec has no sections — add sections with acceptance criteria first",
        )
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"{len(missing)} section(s) missing acceptance criteria: {', '.join(missing[:3])}",
        )


def _autostructure_spec_if_empty(db: Session, document: Document) -> None:
    """When a spec has zero sections, derive them (+ draft ACs) from its markdown body
    deterministically (no LLM key), so the PM AC bar checks real criteria instead of
    hard-failing on a body-only spec. Best-effort — never raises; if the body has no
    detectable criteria this is a no-op and the AC bar still (correctly) blocks."""
    try:
        has_section = db.query(SpecSection.id).filter(
            SpecSection.document_id == document.id).first() is not None
        if has_section:
            return
        from ..services.spec_body_parse import structure_from_body
        structure_from_body(db, document)
        db.flush()
    except Exception:
        logger.exception("auto-structure from body failed for document %s", document.id)


@router.post("/{doc_id}/submit-for-review", response_model=DocumentResponse)
async def submit_spec_for_review(
    owner: str,
    repo: str,
    doc_id: str,
    data: SpecSubmitRequest = SpecSubmitRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """PM — or an agent (submitting EXECUTES work; approving stays human) — submits a spec for
    engineering review (draft → in_review). Gate: every section must have >=1 acceptance criterion."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = _get_spec_or_404(repository, doc_id, db)
    _guard_readiness(document, "in_review")
    # If the spec has no structured sections yet, derive them from the body first (keyless,
    # deterministic) so a body-only spec passes the bar instead of erroring "no sections".
    _autostructure_spec_if_empty(db, document)
    _enforce_ac_bar(document, db)

    document.readiness = SpecReadiness.in_review.value
    document.review_status = "pending"
    if data and data.reviewer_id:
        db.add(DocumentReview(
            document_id=document.id,
            reviewer_id=data.reviewer_id,
            requested_by_id=current_user.id,
            status=ReviewStatus.PENDING,
        ))
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/extract-from-body")
async def extract_spec_from_body(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Derive spec sections + draft acceptance criteria from the document's markdown body,
    deterministically (no LLM key). Structure-editing action — refused when the spec is
    locked (its structure is frozen). Idempotent: re-running skips existing (section,
    description) ACs. Returns the counts created."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = _get_spec_or_404(repository, doc_id, db)
    if document.is_locked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Spec is locked; its structure is frozen.",
        )
    from ..services.spec_body_parse import structure_from_body
    result = structure_from_body(db, document)
    db.commit()
    return result


@router.post("/{doc_id}/approve", response_model=DocumentResponse)
async def approve_spec(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Engineer approves a spec as agent-ready (in_review → agent_ready) and LOCKS it.
    Gate: AC bar + all comments resolved. The lock freezes content so an agent works
    against an immutable spec; it is the hard stop behind the claim gate."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    document = _get_spec_or_404(repository, doc_id, db)
    _require_human(current_user)
    _require_engineer(document, repository, owner, current_user, db)
    _guard_readiness(document, "agent_ready")
    _enforce_ac_bar(document, db)

    from ..services.comment_threads import open_thread_count
    unresolved = open_thread_count(db, document)   # open threads on this version, as the panel shows
    if unresolved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{unresolved} open comment thread(s) must be resolved before approval",
        )

    document.readiness = SpecReadiness.agent_ready.value
    document.review_status = "approved"
    document.is_locked = True
    document.locked_by_id = current_user.id
    document.locked_at = func.now()
    document.lock_reason = "Approved agent-ready (spec gate)"
    db.add(DocumentReview(
        document_id=document.id,
        reviewer_id=current_user.id,
        requested_by_id=current_user.id,
        status=ReviewStatus.APPROVED,
        body="Approved: spec is agent-ready",
    ))
    db.add(DocumentLockLog(document_id=document.id, action="lock", user_id=current_user.id,
                           reason="spec gate: agent_ready"))
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/request-changes", response_model=DocumentResponse)
async def request_spec_changes(
    owner: str,
    repo: str,
    doc_id: str,
    data: SpecRejectRequest = SpecRejectRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Engineer bounces a spec back to the PM (in_review → needs_rework)."""
    repository = get_repo_for_reviewer(owner, repo, doc_id, db, current_user)
    document = _get_spec_or_404(repository, doc_id, db)
    _require_human(current_user)
    _require_engineer(document, repository, owner, current_user, db)
    _guard_readiness(document, "needs_rework")

    document.readiness = SpecReadiness.needs_rework.value
    document.review_status = "changes_requested"
    db.add(DocumentReview(
        document_id=document.id,
        reviewer_id=current_user.id,
        requested_by_id=current_user.id,
        status=ReviewStatus.CHANGES_REQUESTED,
        body=(data.reason if data else None) or "Changes requested",
    ))
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.post("/{doc_id}/resume-editing", response_model=DocumentResponse)
async def resume_spec_editing(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """PM or agent reopens a bounced spec for editing (needs_rework → draft)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = _get_spec_or_404(repository, doc_id, db)
    _guard_readiness(document, "draft")

    document.readiness = SpecReadiness.draft.value
    document.review_status = "pending"
    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


# ── Per-document sharing (viewer / editor grants) — atlas #259 ───────────────

class DocumentShareRequest(BaseModel):
    """Grant access to a document. Provide exactly one grantee: username, team_id, or public.
    team/public grants are FGA-only (require the authorization service enabled)."""
    username: Optional[str] = None
    team_id: Optional[str] = None
    public: bool = False
    role: str = "viewer"  # viewer | editor


def _can_manage_doc_shares(repository: Repository, document: Document, current_user: User, db: Session) -> bool:
    """Who may grant/revoke shares: the repo owner, a workspace owner/admin, or the doc's
    author (mirrors transfer-owner authority)."""
    if repository.owner_id == current_user.id or document.author_id == current_user.id:
        return True
    roles = get_user_roles(current_user.username, _owner_username(db, repository)) or []
    return any(r in ("owner", "admin") for r in roles)


def _owner_username(db: Session, repository: Repository) -> str:
    u = db.query(User).filter(User.id == repository.owner_id).first()
    return u.username if u else ""


def _share_row(db: Session, share: DocumentShare) -> dict:
    grantee = db.query(User).filter(User.id == share.user_id).first()
    granter = db.query(User).filter(User.id == share.granted_by).first() if share.granted_by else None
    return {
        "id": str(share.id),
        "user_id": str(share.user_id),
        "username": grantee.username if grantee else None,
        "role": share.role,
        "granted_by": granter.username if granter else None,
        "created_at": str(share.created_at),
        "kind": "user",
    }


def _fga_extra_share_rows(db: Session, doc_id: str) -> list:
    """Public + team grants for a doc — FGA-only (no DB row), rendered as share rows so the
    dialog can show/revoke them. Empty when FGA is off. Per-user grants are skipped here
    (they come from the DB table)."""
    from ..rbac import fga
    from ..models.team import Team

    rows = []
    for g in fga.list_object_grants(fga.doc(doc_id)):
        u = g["user"]
        if g["role"] == "workspace" or u == "user:*":   # workspace-scoped public (user:* = legacy)
            rows.append({"id": "public", "user_id": "public", "username": "Anyone in the workspace",
                         "role": "viewer", "granted_by": None, "created_at": None, "kind": "public"})
        elif u.startswith("group:") and u.endswith("#member"):
            tid = u[len("group:"):-len("#member")]
            team = db.query(Team).filter(Team.id == tid).first()
            rows.append({"id": f"team:{tid}", "user_id": f"team:{tid}",
                         "username": f"Team: {team.name}" if team else f"Team {tid}",
                         "role": g["role"], "granted_by": None, "created_at": None, "kind": "team"})
    return rows


def _fga_set_share(doc_id, role, *, public=False, group=None) -> None:
    """Write an FGA-only share grant (public/team); tolerate an already-existing tuple."""
    from ..rbac import fga
    try:
        fga.share_document(doc_id, role, public=public, group=group)
    except Exception as e:  # noqa: BLE001
        if "duplicate" not in str(e).lower() and "already" not in str(e).lower():
            raise HTTPException(status_code=502, detail="Failed to write the share to the authorization service")


def _fga_unset_share(doc_id, role, *, public=False, group=None) -> None:
    """Best-effort delete of an FGA-only share tuple (may not exist)."""
    from ..rbac import fga
    try:
        fga.unshare_document(doc_id, role, public=public, group=group)
    except Exception:
        pass


@router.get("/{doc_id}/shares")
async def list_document_shares(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List a document's share grants. Visible to those who can manage shares."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can view shares")
    shares = db.query(DocumentShare).filter(DocumentShare.document_id == doc_id).all()
    return [_share_row(db, s) for s in shares] + _fga_extra_share_rows(db, doc_id)


@router.post("/{doc_id}/shares", status_code=status.HTTP_201_CREATED)
async def add_document_share(
    owner: str, repo: str, doc_id: str,
    data: DocumentShareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Share a document with a teammate at role viewer (read) or editor (edit). Editor is
    content-edit + submit-for-review only — never approve/lock/waive. Idempotent per (doc, user):
    re-granting updates the role."""
    if data.role not in SHARE_ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {SHARE_ROLES}")
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can share")

    # Public / team grants live ONLY in FGA (no DB row) — require the service enabled.
    if data.public or data.team_id:
        from ..rbac import fga
        from ..models.team import Team
        if not fga.enabled():
            raise HTTPException(status_code=400,
                                detail="Public and team sharing require the authorization service (FGA) to be enabled")
        if data.public:
            if data.role != "viewer":
                raise HTTPException(status_code=422, detail="Public sharing is viewer-only")
            if not repository.workspace_id:
                raise HTTPException(status_code=400,
                                    detail="This document's project is not in a workspace; public sharing is unavailable")
            wsp = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            if not wsp:
                raise HTTPException(status_code=400, detail="Workspace not found")
            try:  # workspace-scoped: everyone in THIS workspace (not cross-tenant)
                fga.share_document_workspace(doc_id, wsp.slug)
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to write the share to the authorization service")
            label, row = f"workspace:{wsp.slug}:viewer", {
                "id": "public", "user_id": "public", "username": "Anyone in the workspace",
                "role": "viewer", "granted_by": None, "created_at": None, "kind": "public",
            }
        else:
            if not repository.workspace_id:
                raise HTTPException(status_code=400,
                                    detail="This document's project is not in a workspace; team sharing is unavailable")
            team = db.query(Team).filter(
                Team.id == data.team_id, Team.workspace_id == repository.workspace_id).first()
            if not team:
                raise HTTPException(status_code=404, detail="Team not found in this workspace")
            _fga_unset_share(doc_id, "editor" if data.role == "viewer" else "viewer", group=str(team.id))
            _fga_set_share(doc_id, data.role, group=str(team.id))
            label, row = f"team:{team.name}:{data.role}", {
                "id": f"team:{team.id}", "user_id": f"team:{team.id}", "username": f"Team: {team.name}",
                "role": data.role, "granted_by": None, "created_at": None, "kind": "team",
            }
        activity_log.record_event(
            db, "document_shared", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value=label, comment=document.title,
        )
        return row

    target = _resolve_user(db, data.username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")
    if target.id == document.author_id:
        raise HTTPException(status_code=422, detail="The author already has full access")

    existing = db.query(DocumentShare).filter(
        DocumentShare.document_id == doc_id, DocumentShare.user_id == target.id).first()
    old_role = existing.role if existing else None
    if existing:
        existing.role = data.role
        share = existing
    else:
        share = DocumentShare(document_id=doc_id, user_id=target.id, role=data.role,
                              granted_by=current_user.id)
        db.add(share)
    db.commit()
    db.refresh(share)
    try:  # mirror the document share into FGA (no-op while off)
        from ..rbac import fga
        if old_role and old_role != data.role:
            fga.unshare_document(doc_id, old_role, username=target.username, mirror=True)
        fga.share_document(doc_id, data.role, username=target.username, mirror=True)
    except Exception:
        pass
    activity_log.record_event(
        db, "document_shared", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=f"{target.username}:{data.role}", comment=document.title,
    )
    # Tell the grantee: drop an inbox notification (best-effort, idempotent per (doc, user) via the
    # mentions unique constraint) so a share/invite actually reaches them instead of relying on a
    # pasted link. Never let a notification failure break the share.
    try:
        from ..models.mention import Mention
        already = db.query(Mention).filter(
            Mention.source_type == "doc_share",
            Mention.source_id == document.id,
            Mention.mentioned_user_id == target.id,
        ).first()
        if already is None:
            db.add(Mention(
                source_type="doc_share", source_id=document.id,
                repository_id=repository.id, workspace_id=repository.workspace_id,
                mentioned_user_id=target.id, author_id=current_user.id,
            ))
            db.commit()
    except Exception:
        db.rollback()
    return _share_row(db, share)


@router.delete("/{doc_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document_share(
    owner: str, repo: str, doc_id: str, user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke a document share. Access is removed immediately (no cached allow)."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can revoke shares")

    # FGA-only grants (public / team) — no DB row; drop the tuple(s) for the grantee.
    if user_id == "public" or user_id.startswith("team:"):
        from ..rbac import fga
        if user_id == "public":
            wsp = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first() if repository.workspace_id else None
            if wsp:
                try:
                    fga.unshare_document_workspace(doc_id, wsp.slug)
                except Exception:
                    pass
        else:
            for r in ("viewer", "editor"):
                _fga_unset_share(doc_id, r, group=user_id[len("team:"):])
        activity_log.record_event(
            db, "document_unshared", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value=user_id, comment=document.title,
        )
        return

    row = db.query(DocumentShare).filter(
        DocumentShare.document_id == doc_id, DocumentShare.user_id == user_id).first()
    revoked_role = row.role if row else None
    db.query(DocumentShare).filter(
        DocumentShare.document_id == doc_id, DocumentShare.user_id == user_id).delete()
    db.commit()
    if revoked_role:
        try:  # mirror the revoke into FGA (no-op while off)
            from ..rbac import fga
            u = db.query(User).filter(User.id == user_id).first()
            if u:
                fga.unshare_document(doc_id, revoked_role, username=u.username, mirror=True)
        except Exception:
            pass
    activity_log.record_event(
        db, "document_unshared", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=str(user_id), comment=document.title,
    )


# ── Share links — a secret, revocable link that grants viewer on open (atlas #272) ──
# Unlike a per-user share, ANY signed-in user who opens the link is granted viewer access
# to this doc (claim-on-open), much like a doc share link.

class ShareLinkRedeem(BaseModel):
    token: str


def _share_link_url(owner: str, repo: str, doc_id: str, token: str) -> str:
    base = (settings.FRONTEND_BASE_URL or "").rstrip("/")
    return f"{base}/builder?owner={owner}&repo={repo}&doc={doc_id}&s={token}"


def _active_share_link(db: Session, doc_id: str) -> Optional[DocumentShareLink]:
    return (db.query(DocumentShareLink)
            .filter(DocumentShareLink.document_id == doc_id, DocumentShareLink.revoked_at.is_(None))
            .order_by(DocumentShareLink.created_at.desc())
            .first())


@router.get("/{doc_id}/share-link")
async def get_document_share_link(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return this doc's active share link (or ``{link: null}``). Manage-authority only."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can manage the share link")
    link = _active_share_link(db, doc_id)
    if not link:
        return {"link": None}
    return {"link": {"url": _share_link_url(owner, repo, doc_id, link.token),
                     "token": link.token, "role": link.role, "created_at": link.created_at}}


@router.post("/{doc_id}/share-link", status_code=status.HTTP_201_CREATED)
async def create_document_share_link(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mint (or return the existing) share link for this doc. Manage-authority only. Idempotent:
    one active link per doc — re-calling returns the same link rather than rotating it."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can create a share link")
    link = _active_share_link(db, doc_id)
    if not link:
        link = DocumentShareLink(
            document_id=document.id, token=secrets.token_urlsafe(32),
            role="viewer", created_by=current_user.id)
        db.add(link)
        db.commit()
        db.refresh(link)
        activity_log.record_event(
            db, "document_shared", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value="share-link:viewer", comment=document.title,
        )
    return {"link": {"url": _share_link_url(owner, repo, doc_id, link.token),
                     "token": link.token, "role": link.role, "created_at": link.created_at}}


@router.delete("/{doc_id}/share-link", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_document_share_link(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Disable the doc's share link — every existing copy stops working immediately."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not _can_manage_doc_shares(repository, document, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner, a workspace owner/admin, or the doc author can revoke the share link")
    now = func.now()
    db.query(DocumentShareLink).filter(
        DocumentShareLink.document_id == doc_id, DocumentShareLink.revoked_at.is_(None)
    ).update({DocumentShareLink.revoked_at: now}, synchronize_session=False)
    db.commit()
    activity_log.record_event(
        db, "document_unshared", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value="share-link", comment=document.title,
    )
    return


@router.post("/{doc_id}/share-link/redeem")
async def redeem_document_share_link(
    owner: str, repo: str, doc_id: str,
    data: ShareLinkRedeem,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Open a share link: the signed-in caller is granted viewer access to the doc (claim-on-open).
    Deliberately NOT gated on prior doc access — a valid, unrevoked token IS the authorization.
    Idempotent per (doc, user); the doc author / an existing grantee just no-ops through."""
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    link = (db.query(DocumentShareLink)
            .filter(DocumentShareLink.token == data.token,
                    DocumentShareLink.document_id == document.id,
                    DocumentShareLink.revoked_at.is_(None))
            .first())
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This share link is invalid or has been disabled")
    # The author already has full access; anyone else gets a viewer grant if they don't have one.
    if current_user.id != document.author_id:
        existing = db.query(DocumentShare).filter(
            DocumentShare.document_id == document.id, DocumentShare.user_id == current_user.id).first()
        if not existing:
            db.add(DocumentShare(document_id=document.id, user_id=current_user.id,
                                 role=link.role, granted_by=link.created_by))
            db.commit()
            try:  # mirror into FGA (no-op while off)
                from ..rbac import fga
                fga.share_document(str(document.id), link.role, username=current_user.username, mirror=True)
            except Exception:
                pass
    return {"ok": True, "doc_id": str(document.id), "role": link.role,
            "spec_url": f"/{owner}/{repo}/docs/{document.id}"}


# ── Shared spec session — a persisted, live-fanned-out conversation per spec (atlas #464 P2) ──
# A "session" is the spec doc: everyone who can read it shares one conversation. Turns are stored
# and published on the run_stream topic ``specsession:{doc_id}`` for live delivery + late-join replay.

_SESSION_KEEPALIVE_SECS = 15.0


class SessionMessageIn(BaseModel):
    role: str = "user"
    content: str = ""
    meta: Optional[dict] = None


def _session_topic(doc_id) -> str:
    return f"specsession:{doc_id}"


def _session_msg_dict(m: SessionMessage, author_name: Optional[str]) -> dict:
    return {
        "id": str(m.id),
        "document_id": str(m.document_id),
        "author_id": str(m.author_id) if m.author_id else None,
        "author_username": author_name,
        "role": m.role,
        "content": m.content or "",
        "meta": m.meta or {},
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _doc_for_session(owner: str, repo: str, doc_id: str, db: Session):
    repository = _repo_only_or_404(owner, repo, db)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return repository, document


@router.get("/{doc_id}/session/messages")
async def list_session_messages(
    owner: str, repo: str, doc_id: str,
    limit: int = Query(300, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Replay the spec's shared conversation (late-join). Any reader of the doc can see it."""
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_read(db, repository, document, current_user)
    rows = (db.query(SessionMessage)
            .filter(SessionMessage.document_id == document.id)
            .order_by(SessionMessage.created_at.asc())
            .limit(limit).all())
    ids = {r.author_id for r in rows if r.author_id}
    names = {}
    if ids:
        for u in db.query(User).filter(User.id.in_(ids)).all():
            names[u.id] = u.username
    return {"messages": [_session_msg_dict(m, names.get(m.author_id)) for m in rows]}


@router.post("/{doc_id}/session/messages", status_code=status.HTTP_201_CREATED)
async def post_session_message(
    owner: str, repo: str, doc_id: str,
    data: SessionMessageIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a turn to the spec's shared conversation and fan it out live to every participant.
    Any reader may post (participation) — a chat message doesn't mutate the spec."""
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_read(db, repository, document, current_user)
    role = data.role if data.role in SESSION_MESSAGE_ROLES else "user"
    content = (data.content or "").strip()
    if not content and not (data.meta or {}):
        raise HTTPException(status_code=422, detail="Empty message")
    # Unify (atlas #527): the doc's thread IS a ChatSession — bind the turn to it so
    # session_id is always set, even via this legacy per-doc endpoint.
    from ..services import chat_sessions as chat_session_svc
    session = chat_session_svc.get_or_create_for_document(db, document)
    msg = SessionMessage(session_id=session.id, document_id=document.id, author_id=current_user.id,
                         role=role, content=content, meta=data.meta or None)
    db.add(msg); db.commit(); db.refresh(msg)
    payload = _session_msg_dict(msg, current_user.username)
    try:  # best-effort live fan-out; the stored row is the source of truth for replay
        run_stream.publish(_session_topic(document.id),
                           {"type": "session_message", "message": payload}, repo_id=repository.id)
    except Exception:  # pragma: no cover
        pass
    return payload


@router.get("/{doc_id}/session/stream")
async def stream_session(
    owner: str, repo: str, doc_id: str,
    request: Request,
    token: Optional[str] = Query(None, description="JWT access token for EventSource clients"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Live SSE feed of the spec's shared conversation — mirrors the run stream. Accepts ``?token=``
    for EventSource; any reader of the doc may subscribe."""
    if current_user is None and token:
        uid = verify_token(token, token_type="access")
        if uid:
            current_user = db.query(User).filter(User.id == uid).first()
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_read(db, repository, document, current_user)
    topic = _session_topic(document.id)
    db.close()  # don't hold the session open for the life of the stream

    async def event_generator():
        queue = run_stream.subscribe(topic)
        try:
            yield f"data: {json.dumps({'type': 'connected', 'topic': topic})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=_SESSION_KEEPALIVE_SECS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=str)}\n\n"
        finally:
            run_stream.unsubscribe(topic, queue)

    return StreamingResponse(
        event_generator(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})


# ── Advisory spec review — judgmental reviewer lenses + conflict arbitration (atlas #263 §3) ──
# The JUDGMENTAL layer, kept separate from the deterministic lints (readiness badge). Findings
# ADVISE only — they never gate release; a human resolves each (accept/dismiss), recording the call.

class ReviewResolve(BaseModel):
    action: str            # "accept" | "dismiss"
    note: str = ""


def _review_to_dict(r: SpecReviewFinding) -> dict:
    return {"id": str(r.id), "lens": r.lens, "severity": r.severity, "title": r.title,
            "detail": r.detail or "", "status": r.status, "resolution": r.resolution,
            "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None}


@router.get("/{doc_id}/review")
async def list_spec_review(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Advisory review findings for this spec (open + resolved). Any reader may see them."""
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_read(db, repository, document, current_user)
    rows = (db.query(SpecReviewFinding)
            .filter(SpecReviewFinding.document_id == document.id)
            .order_by(SpecReviewFinding.created_at.desc()).all())
    return {"findings": [_review_to_dict(r) for r in rows]}


@router.post("/{doc_id}/review")
async def run_spec_review(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Run the advisory reviewer lenses (in parallel) + a conflict pass; returns fresh OPEN findings.
    Editor authority (it's an authoring action + costs an LLM call). Findings never gate release."""
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_write(db, repository, document, current_user)
    from ..services import (ai_stage_resolver, spec_review,
                            capability_override, capability_contract, command_dispatch)

    # Capability override: a bound external 'review' agent runs the review instead of the in-app
    # lenses. Its validated findings are persisted like native ones. Fail-closed. (commands/bindings)
    _cmd = capability_override.resolve(db, repository, "review")
    if _cmd is not None:
        _rev = (db.query(DocumentRevision)
                .filter(DocumentRevision.id == document.current_revision_id).first())
        _body = ((_rev.content_text if _rev else "") or "").strip()
        try:
            _out = command_dispatch.dispatch_sync(db, _cmd, {
                "capability": "review", "contract_version": capability_contract.CONTRACT_VERSION,
                "document_id": str(document.id), "title": document.title, "spec": _body,
            })
            _validated = capability_contract.validate("review", _out)
        except command_dispatch.DispatchError as e:
            raise HTTPException(status_code=502, detail=f"External review workflow failed: {e}")
        except capability_contract.ContractError as e:
            raise HTTPException(status_code=422, detail=f"External review workflow returned invalid output: {e}")
        return {"findings": spec_review.persist_external_findings(db, document, _validated["findings"])}

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds.api_key:
        raise HTTPException(status_code=400, detail=(
            "The reviewer isn't configured for this workspace yet — set an Anthropic API key in "
            "workspace settings to enable it."))
    findings = await spec_review.run_review(db, document, creds)
    return {"findings": findings}


@router.post("/{doc_id}/review/{finding_id}/resolve")
async def resolve_spec_review(
    owner: str, repo: str, doc_id: str, finding_id: str,
    data: ReviewResolve,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record the human decision on a finding (accept / dismiss + an optional note) — the explicit
    arbitration the essay calls for. A dismissed finding won't re-surface on the next review run."""
    repository, document = _doc_for_session(owner, repo, doc_id, db)
    doc_access.ensure_doc_write(db, repository, document, current_user)
    action = (data.action or "").lower()
    if action not in ("accept", "dismiss"):
        raise HTTPException(status_code=422, detail="action must be 'accept' or 'dismiss'")
    row = db.query(SpecReviewFinding).filter(
        SpecReviewFinding.id == finding_id, SpecReviewFinding.document_id == document.id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found")
    row.status = "accepted" if action == "accept" else "dismissed"
    row.resolution = (data.note or "").strip() or None
    row.resolved_by = current_user.id
    row.resolved_at = func.now()
    db.commit()
    db.refresh(row)
    return _review_to_dict(row)


# ── Spec Planner (SDLC refiner) — propose an epic + INVEST user stories (atlas #planner) ──

class PlanAnswer(BaseModel):
    question: str
    answer: str = ""


class PlanRequest(BaseModel):
    answers: list[PlanAnswer] = []


@router.post("/{doc_id}/plan")
async def propose_spec_plan(
    owner: str, repo: str, doc_id: str,
    body: PlanRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Propose an epic + INVEST user stories (BDD acceptance criteria) for this spec, plus the
    clarifying questions a human should answer. PROPOSE-ONLY — creates nothing; a human confirms,
    then the existing create path runs (decision 01461875: planner questions gate creation).
    ``answers`` feeds prior clarifying Q&A back in for the multi-turn refinement loop."""
    from ..services import (spec_planner, capability_override, capability_contract, command_dispatch)
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    answers = [a.model_dump() for a in body.answers] if (body and body.answers) else None

    # Capability override: a bound external 'plan' agent proposes the epic + stories. Propose-only —
    # a human still confirms before anything is created. Fail-closed. (commands/bindings)
    _cmd = capability_override.resolve(db, repository, "plan")
    if _cmd is not None:
        _rev = (db.query(DocumentRevision)
                .filter(DocumentRevision.id == document.current_revision_id).first())
        _body = ((_rev.content_text if _rev else "") or "").strip()
        try:
            _out = command_dispatch.dispatch_sync(db, _cmd, {
                "capability": "plan", "contract_version": capability_contract.CONTRACT_VERSION,
                "document_id": str(document.id), "title": document.title, "spec": _body,
                "answers": answers or [],
            })
            return capability_contract.validate("plan", _out)
        except command_dispatch.DispatchError as e:
            raise HTTPException(status_code=502, detail=f"External plan workflow failed: {e}")
        except capability_contract.ContractError as e:
            raise HTTPException(status_code=422, detail=f"External plan workflow returned invalid output: {e}")

    return spec_planner.propose_plan(db, document, answers=answers)


@router.post("/{doc_id}/plan/stream")
async def stream_spec_plan(
    owner: str, repo: str, doc_id: str,
    body: PlanRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Streaming twin of POST /plan: open a background ``spec_planner`` run and hand it to the
    RunEngine port (dispatch payload = run_id only), returning the run id + ``stream_url`` so the
    caller can watch the planner *think* live at GET /api/v1/runs/{run_id}/stream. Same
    PROPOSE-ONLY semantics — the run streams reasoning + the plan proposal and creates nothing;
    a human still confirms via /plan/create."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    answers = [a.model_dump() for a in body.answers] if (body and body.answers) else None

    # A plan is pinned to the revision it is generated from, and running the planner hard-locks
    # the spec (chosen semantics): edits are blocked until a human unlocks, and clicking Plan
    # again re-pins to the (possibly newer) current revision and re-locks — the fresh run
    # supersedes the previous plan. Provenance (which revision) lives in engine_input so the run
    # timeline + Plan dialog can show "planned from revision N".
    pinned_rev = (db.query(DocumentRevision)
                  .filter(DocumentRevision.id == document.current_revision_id).first())
    document.is_locked = True
    document.locked_by_id = current_user.id
    document.locked_at = func.now()

    # Build the run directly (not run_lifecycle.open_run, whose session-adoption path could
    # attach to an unrelated running run). Self-describing: the whole kickoff lives in
    # engine_input so dispatch carries run_id only; the workspace key resolves at run time.
    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name="spec-planner",
        model=settings.SPEC_EXTRACTION_MODEL,
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        runtime="spec_planner",
        engine_input={
            "document_id": str(document.id),
            "answers": answers,
            "model": settings.SPEC_EXTRACTION_MODEL,
            "revision_id": str(document.current_revision_id) if document.current_revision_id else None,
            "revision_number": pinned_rev.revision_number if pinned_rev else None,
        },
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream",
            "locked": True,
            "revision_id": str(document.current_revision_id) if document.current_revision_id else None,
            "revision_number": pinned_rev.revision_number if pinned_rev else None}


@router.get("/{doc_id}/plan/latest")
async def latest_spec_plan(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The most recent spec_planner run for this doc, so the Plan UI can RESTORE the last proposal
    instead of launching a fresh (spec-locking) run every time it opens (atlas #463). Returns the
    run id — the caller hydrates the proposal from its timeline (GET /runs/{id}/events) exactly like
    the live path — plus the pinned revision + lock state. ``run_id`` is null when the planner has
    never run for this document."""
    from ..models.agent_trace import AgentRun
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    run = (
        db.query(AgentRun)
        .filter(AgentRun.runtime == "spec_planner",
                AgentRun.engine_input["document_id"].astext == str(document.id))
        .order_by(AgentRun.started_at.desc())
        .first()
    )
    if run is None:
        return {"run_id": None, "status": None, "revision_number": None, "locked": document.is_locked}
    ei = run.engine_input or {}
    return {"run_id": str(run.id), "status": run.status,
            "revision_number": ei.get("revision_number"), "locked": document.is_locked}


# ── Clarifying / open questions: answer them, then refine the spec (atlas #263) ──

def _question_dict(q: SpecQuestion) -> dict:
    return {
        "id": str(q.id), "ref": getattr(q, "ref", None), "question": q.question, "answer": q.answer,
        "status": q.status, "source": q.source,
        "classification": getattr(q, "classification", None) or "unknown",
        "options": q.options or [], "multi": bool(q.multi),
        "answered_at": str(q.answered_at) if q.answered_at else None,
        "applied_at": str(q.applied_at) if q.applied_at else None,
    }


@router.get("/{doc_id}/questions")
async def list_spec_questions(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The clarifying/open questions captured for this spec (open first, then answered)."""
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    rows = (db.query(SpecQuestion)
            .filter(SpecQuestion.document_id == document.id)
            .order_by(SpecQuestion.status.asc(), SpecQuestion.created_at.asc())
            .all())
    return {"questions": [_question_dict(q) for q in rows]}


class AnswerRequest(BaseModel):
    answer: str = ""


@router.post("/{doc_id}/questions/{qid}/answer")
async def answer_spec_question(
    owner: str, repo: str, doc_id: str, qid: str,
    body: AnswerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record a human's answer to a clarifying question (empty answer reopens it)."""
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    q = (db.query(SpecQuestion)
         .filter(SpecQuestion.id == qid, SpecQuestion.document_id == document.id).first())
    if q is None:
        raise HTTPException(status_code=404, detail="question not found")
    text = (body.answer or "").strip()
    q.answer = text or None
    q.status = "answered" if text else "open"
    # §15 taxonomy (atlas #612): an answered question is now "known"; reopening drops it to "unknown".
    q.classification = "known" if text else "unknown"
    q.answered_by_id = current_user.id if text else None
    q.answered_at = func.now() if text else None
    # Flush + refresh so answered_at (set via func.now()) reads back as a real datetime for the
    # decision mirror rather than an unresolved SQL clause.
    db.flush(); db.refresh(q)
    # Mirror into the unified decisions surface (best-effort; must not fail answering).
    try:
        from ..services import decision_capture
        decision_capture.record_spec_question_decision(db, q, document)
    except Exception:
        logger.exception("spec-question decision mirror failed for question %s", q.id)
    db.commit(); db.refresh(q)
    return _question_dict(q)


@router.post("/{doc_id}/questions/{qid}/dismiss")
async def dismiss_spec_question(
    owner: str, repo: str, doc_id: str, qid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle a clarifying question as dismissed (not applicable) <-> open. Dismissing resolves it
    without an answer so it no longer blocks Refine; toggling again reopens it. Human action."""
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    q = (db.query(SpecQuestion)
         .filter(SpecQuestion.id == qid, SpecQuestion.document_id == document.id).first())
    if q is None:
        raise HTTPException(status_code=404, detail="question not found")
    q.status = "open" if q.status == "dismissed" else "dismissed"
    if q.status == "dismissed":
        q.answer = None
        q.answered_by_id = None
        q.answered_at = None
    db.commit(); db.refresh(q)
    return _question_dict(q)


@router.post("/{doc_id}/questions/mark-applied")
async def mark_questions_applied(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark answered-but-unapplied clarifying questions as folded into the spec (atlas #263).

    Called by the Builder after a refine is applied (a new revision is written): stamps each
    ``answered`` question that has no ``applied_at`` with now + the doc's current revision. Gives a
    true "refine ran after answering" record — so the panel hides the Refine action and the resolved
    questions — instead of the answered_at-vs-revision timestamp proxy (which unrelated revisions
    could fool). Idempotent: already-applied questions are left untouched."""
    from datetime import datetime, timezone
    _, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    rows = (db.query(SpecQuestion)
            .filter(SpecQuestion.document_id == document.id,
                    SpecQuestion.status == "answered",
                    SpecQuestion.applied_at.is_(None))
            .all())
    now = datetime.now(timezone.utc)
    for q in rows:
        q.applied_at = now
        q.applied_revision_id = document.current_revision_id
    db.commit()
    return {"marked": len(rows)}


class RefineRequest(BaseModel):
    # Optional free-text change ("add rate-limiting to FR-2"). Without it, refine folds in the
    # answered clarifying questions (the guided loop).
    instruction: Optional[str] = None
    # Extra reference documents (same project) whose content is fed to the refiner as authoritative
    # context — the "attach additional reference" affordance in the Builder composer.
    reference_document_ids: Optional[list[str]] = None
    # Skills picked in the chat composer to fold into the refiner's guidance (atlas #634 P2). Refine
    # is a direct LLM call, so these are injected inline (only the selected ones).
    skill_slugs: Optional[list[str]] = None
    # Propose-only (atlas #446): compute the revised spec SYNCHRONOUSLY and return it WITHOUT
    # persisting, so the Builder can show a diff and apply on confirm (via POST .../revisions).
    # Uses the same ID-preserving prompt as the run path, so conformance is unaffected.
    preview: Optional[bool] = None


@router.post("/{doc_id}/refine")
async def refine_spec(
    owner: str, repo: str, doc_id: str,
    body: Optional[RefineRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Refine the spec — fold in answered clarifying questions and/or a free-text ``instruction`` —
    a streamed ``spec_writer`` run that rewrites the doc (new revision), PRESERVING stable IDs.
    Returns {run_id, stream_url}."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher, spec_questions

    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    instruction = (body.instruction.strip() if (body and body.instruction) else "")
    qa = spec_questions.answered_pairs(db, document.id)
    # Questions-driven refine requires all clarifying questions resolved + at least one answered. A
    # free-text instruction may refine at any time (and still folds in any answered Q&A that exist).
    if not instruction:
        open_count = (db.query(SpecQuestion)
                      .filter(SpecQuestion.document_id == document.id,
                              SpecQuestion.status == "open").count())
        if open_count:
            raise HTTPException(status_code=400,
                                detail=f"Answer or dismiss all clarifying questions before refining "
                                       f"({open_count} still open).")
        if not qa:
            raise HTTPException(status_code=400,
                                detail="Answer a clarifying question or pass an instruction to refine.")
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == document.current_revision_id).first())
    content = (rev.content_text if rev else "") or ""

    parts = [f"Refine the product specification titled \"{document.title}\"."]
    if instruction:
        parts.append(f"Apply this requested change: {instruction}")
    if qa:
        qa_block = "\n".join(f"- Q: {a['question']}\n  A: {a['answer']}" for a in qa)
        parts.append("Incorporate the answers to its clarifying questions (resolve each in the "
                     "relevant sections; remove them from 'Open questions'; keep any unanswered):\n"
                     + qa_block)
    parts.append("PRESERVE every existing stable identifier EXACTLY (G-N, NG-N, FR-N, NFR-N, AC-N) — "
                 "do NOT renumber or reorder existing items; give any newly-added item the next "
                 "unused number in its section; keep each acceptance criterion's '(verifies FR-N)' "
                 "reference consistent. This keeps requirements trackable across revisions.")
    parts.append(f"Current spec:\n\"\"\"\n{content}\n\"\"\"")
    prompt = "\n\n".join(parts)

    # Validate attached reference docs against everything the user can access (any project, not just
    # this one), then hand them to the writer engine, which prepends their content as authoritative
    # context (the same path generate uses).
    ref_ids: list[str] = []
    if body and body.reference_document_ids:
        from ..core.access import listable_repo_ids_for_user
        allowed = listable_repo_ids_for_user(db, current_user)
        valid = {str(r[0]) for r in db.query(Document.id).filter(
            Document.id.in_(body.reference_document_ids),
            Document.repository_id.in_(allowed) if allowed else False).all()}
        ref_ids = [str(rid) for rid in body.reference_document_ids if str(rid) in valid]

    # Propose-only preview (atlas #446): synchronously produce the revised spec WITHOUT persisting,
    # so the Builder shows a diff + Apply gate (Apply = POST .../revisions). Honors the document
    # type's structure like the generate/run path — injects the type's section clause AND auto-repairs
    # a dropped required section before the human reviews the diff (atlas #372).
    if body and body.preview:
        # One shared refine engine (spec_refine) backs BOTH the composer's /refine AND the SpecOps
        # change loop: it honors a bound external 'refine' agent (fail-closed, contract-validated) and
        # otherwise runs the in-app spec_writer — structure-aware, auto-repairing a dropped required
        # section, with AC dedupe. Fail CLOSED — a bound override that errors or returns the wrong
        # shape surfaces a clear error, never silently the built-in. ref_ids were access-validated above.
        from ..services import spec_refine, capability_contract, command_dispatch
        try:
            result = spec_refine.refine_body(
                db, document, repository, instruction=instruction, qa=qa,
                reference_document_ids=ref_ids, skill_slugs=(body.skill_slugs if body else None))
        except command_dispatch.DispatchError as e:
            raise HTTPException(status_code=502, detail=f"External refine workflow failed: {e}")
        except capability_contract.ContractError as e:
            raise HTTPException(status_code=422,
                                detail=f"External refine workflow returned invalid output: {e}")
        except spec_refine.RefineNotConfigured as e:
            raise HTTPException(status_code=400, detail=str(e))
        except spec_refine.RefineEmpty as e:
            raise HTTPException(status_code=502, detail=str(e))
        resp = {"preview": True, "proposed_body": result["revised_body"],
                "current_body": result["current_body"]}
        if result["source"] == "command_override":
            resp["source"] = "command_override"
            resp["command"] = result["command"]
        return resp

    run = AgentRun(
        agent_user_id=current_user.id, agent_name="spec-writer",
        model=settings.SPEC_EXTRACTION_MODEL,
        repository_id=repository.id, workspace_id=repository.workspace_id,
        runtime="spec_writer",
        engine_input={"document_id": str(document.id), "prompt": prompt,
                      "model": settings.SPEC_EXTRACTION_MODEL, "mode": "refine",
                      "reference_document_ids": ref_ids},
        status="running",
    )
    db.add(run); db.commit(); db.refresh(run)
    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream"}


class SectionRefineRequest(BaseModel):
    section_title: str = Field(..., min_length=1, description="Heading text of the section to refine")
    instruction: str = Field(..., min_length=1, description="What to change in that section")
    preview: bool = Field(False, description="Return the proposed body for review instead of writing it")


def _locate_section(content: str, title: str):
    """(start_line, end_line, level, heading_text) of the FIRST heading matching ``title``, or None.
    The block runs from the heading up to — but not including — the next heading of the same-or-higher
    level, so a section owns its subsections."""
    import re
    heading = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")

    def norm(t: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()

    lines = content.split("\n")
    want = norm(title)
    heads = []  # (line_index, level, text)
    for i, ln in enumerate(lines):
        m = heading.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    for pos, (idx, level, text) in enumerate(heads):
        if norm(text) == want:
            end = len(lines)
            for j in range(pos + 1, len(heads)):
                if heads[j][1] <= level:
                    end = heads[j][0]
                    break
            return idx, end, level, text
    return None


@router.post("/{doc_id}/glossary-check")
async def glossary_check_document(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Check this document against the authored glossary (atlas #688) — flag coined synonyms + terms
    used in contradiction of their definition, filing each as an open question on the doc. Returns the
    findings + how many new questions were filed."""
    from ..services import glossary_check
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    ws_id = getattr(document, "workspace_id", None) or getattr(repository, "workspace_id", None)
    findings = glossary_check.check_document(db, document, ws_id)
    filed = glossary_check.file_findings(db, document, findings)
    return {"findings": findings, "filed": filed}


@router.post("/{doc_id}/glossary-propose-terms")
async def glossary_propose_terms(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Propose glossary definitions for domain terms this doc introduces that aren't defined yet (atlas
    #689) — creates 'suggested' definitions a human verifies in the Glossary. Returns the proposals."""
    from ..services import glossary_authoring
    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    ws_id = getattr(document, "workspace_id", None) or getattr(repository, "workspace_id", None)
    proposed = glossary_authoring.propose_terms(db, document, ws_id, actor_id=current_user.id)
    return {"proposed": proposed, "count": len(proposed)}


@router.post("/{doc_id}/sections/refine")
async def refine_section(
    owner: str, repo: str, doc_id: str,
    body: SectionRefineRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Section-scoped refine (atlas #401): rewrite exactly ONE section with AI and splice it back,
    leaving every other section byte-for-byte identical (the whole-doc refine can't promise that).
    Synchronous — returns the updated body. Persists a new revision + re-chunk + re-extract / score /
    structure / KB-index, exactly like any other spec edit."""
    import re
    from ..services import ai_stage_resolver
    from ..services.llm import call_llm

    repository, document = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    # Base on the working DRAFT head when one is open (so chat edits accumulate), else the live version.
    _base_rev_id = document.draft_revision_id or document.current_revision_id
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == _base_rev_id).first()
    content = (rev.content_text if rev else "") or ""
    loc = _locate_section(content, body.section_title)
    if loc is None:
        raise HTTPException(status_code=404, detail=f"Section '{body.section_title}' not found in the spec")
    start, end, _level, heading = loc

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds or not getattr(creds, "api_key", None):
        raise HTTPException(status_code=400,
                            detail="The spec writer isn't configured for this workspace yet.")

    lines = content.split("\n")
    block = "\n".join(lines[start:end]).strip("\n")
    system = (
        "You are editing ONE section of a product specification. Rewrite ONLY the section you are "
        "given, applying the instruction. Keep its Markdown heading (same level and title unless the "
        "instruction changes the title). PRESERVE every existing stable identifier (G-N, NG-N, FR-N, "
        "NFR-N, AC-N) EXACTLY and keep each acceptance criterion's '(verifies FR-N)' reference. Output "
        "ONLY the rewritten section's Markdown, starting with its heading — no other sections, no "
        "preamble, no surrounding code fence."
    )
    user = (f"Document: {document.title}\n\nInstruction: {body.instruction}\n\n"
            f"Section to rewrite:\n\"\"\"\n{block}\n\"\"\"")
    # Authored glossary grounding (atlas #687) — relevant to this section + the instruction. Fail-open.
    from ..services import glossary_grounding
    _gloss = glossary_grounding.build_block(
        db, workspace_id=getattr(document, "workspace_id", None), scope_text=f"{body.instruction}\n\n{block}",
        repository=repository)
    if _gloss:
        user = f"{_gloss}\n\n{user}"
    new_block = (call_llm(system, user, model=creds.model, api_key=creds.api_key) or "").strip()
    if not new_block:
        raise HTTPException(status_code=502, detail="The writer returned no content for that section.")
    # Strip an accidental ```-fence wrapper if the model added one.
    if new_block.startswith("```"):
        new_block = re.sub(r"^```[a-zA-Z0-9]*\n?", "", new_block)
        new_block = re.sub(r"\n?```\s*$", "", new_block).strip()

    new_content = "\n".join(lines[:start] + new_block.split("\n") + lines[end:])

    if body.preview:
        # Propose-only (parity with the whole-spec /refine preview): return the full doc body with just
        # this section spliced, so the chat shows a diff + Apply gate. No write until the human applies.
        return {"preview": True, "proposed_body": new_content, "current_body": content,
                "section": heading}

    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id).scalar() or 0
    revision = DocumentRevision(
        document_id=document.id, revision_number=max_rev + 1,
        editor_id=current_user.id, title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": new_content},
        content_html="", content_text=new_content,
        summary=f"Refined section: {heading}",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)  # rebuild retrieval chunks for the new content
    db.commit()
    db.refresh(revision)

    _schedule_spec_extraction(document.id)  # re-draft AC + test specs for human review
    _schedule_spec_scoring(document.id)     # re-score quality for the new revision
    _schedule_spec_structure(document.id)   # re-check required-structure coverage (the badge)
    _schedule_doc_embedding(document.id)    # pgvector-embed the new chunks for hybrid retrieval
    _schedule_onyx_index(document.id)        # re-index new content into the workspace KB

    return {
        "document_id": str(document.id),
        "revision_number": revision.revision_number,
        "section": heading,
        "content_text": new_content,
    }


# ── Spec Planner: confirm a reviewed plan -> create the epic + user-story issues ──

_PLAN_PRIORITY = {"urgent": "critical", "critical": "critical", "high": "high",
                  "normal": "normal", "low": "low"}


class PlanACIn(BaseModel):
    given: str = ""
    when: str = ""
    then: str = ""
    text: str = ""


class PlanStoryIn(BaseModel):
    title: str
    as_a: str = ""
    i_want: str = ""
    so_that: str = ""
    priority: str = "normal"
    business_context: str = ""
    acceptance_criteria: list[PlanACIn] = []


class PlanCreateRequest(BaseModel):
    epic: Optional[dict] = None          # {title, summary}
    stories: list[PlanStoryIn] = []
    create_epic: bool = True


def _story_body(s: PlanStoryIn) -> str:
    parts: list[str] = []
    if s.as_a or s.i_want or s.so_that:
        parts.append(f"As a {s.as_a or '…'}, I want {s.i_want or '…'}, so that {s.so_that or '…'}.")
    if s.business_context:
        parts.append(f"\n**Business context:** {s.business_context}")
    acs = []
    for ac in s.acceptance_criteria:
        if ac.text:
            acs.append(f"- {ac.text}")
        elif ac.given or ac.when or ac.then:
            acs.append(f"- **Given** {ac.given} **When** {ac.when} **Then** {ac.then}")
    if acs:
        parts.append("\n## Acceptance Criteria\n" + "\n".join(acs))
    return "\n".join(parts).strip()


def _ac_description(ac: PlanACIn) -> str:
    """Render a plan AC (BDD or free-text) into a single AcceptanceCriterion description."""
    if ac.text:
        return ac.text.strip()
    parts = []
    if ac.given:
        parts.append(f"Given {ac.given}")
    if ac.when:
        parts.append(f"When {ac.when}")
    if ac.then:
        parts.append(f"Then {ac.then}")
    return " ".join(parts).strip()


def _persist_story_acs(db: Session, doc_id, issue: Issue, s: PlanStoryIn, position: int) -> None:
    """Persist a story's acceptance criteria as first-class ``AcceptanceCriterion`` rows under a
    ``SpecSection`` tied to the story issue (``linked_issue_id``) — the queryable + verifiable form
    of the plan's ACs, so the wedge closes spec→AC→verify instead of leaving ACs as issue-body
    prose. Reuses the existing AC machinery (stable ``next_ac_ref``, not_met default). ORM writes
    here bypass the spec-lock guard on purpose: these rows are system-derived from the human-
    confirmed plan, not a human edit of a locked document."""
    section = SpecSection(
        document_id=doc_id,
        title=s.title[:500],
        content=_story_body(s) or s.title,
        position=position,
        linked_issue_id=issue.id,
        status="not_started",
    )
    db.add(section)
    db.flush()
    ac_pos = 0
    for ac in s.acceptance_criteria:
        desc = _ac_description(ac)
        if not desc:
            continue
        db.add(AcceptanceCriterion(
            section_id=section.id,
            ref=next_ac_ref(db, doc_id),
            description=desc,
            position=ac_pos,
        ))
        db.flush()  # so next_ac_ref sees this row when numbering the next
        ac_pos += 1


@router.post("/{doc_id}/plan/create")
async def create_from_plan(
    owner: str, repo: str, doc_id: str,
    body: PlanCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create the reviewed plan: an epic (optional) + one user-story issue per story, each
    parented under the epic and linked to this spec. This is the human-confirmed step the
    planner gates on (decision 01461875). Idempotency is the caller's concern (re-submitting
    creates new issues)."""
    from ..services import issue_graph
    repository = get_repository_or_404(owner, repo, db, current_user)
    doc = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not body.stories and not (body.create_epic and body.epic):
        raise HTTPException(status_code=422, detail="Nothing to create")

    # Acquire the per-repo allocation lock + base number once; the advisory lock is held for the
    # whole transaction, so the in-loop increments below are collision-free (atlas #420).
    from ..services.issue_numbering import allocate_issue_number
    n = allocate_issue_number(db, repository.id) - 1

    def _new_issue(title: str, bodytext: str, itype: str, priority: str) -> Issue:
        nonlocal n
        n += 1
        issue = Issue(repository_id=repository.id, number=n, title=title[:255],
                      body=bodytext, state="open", type=itype,
                      priority=_PLAN_PRIORITY.get((priority or "").lower(), "normal"),
                      author_id=current_user.id)
        db.add(issue)
        db.flush()
        db.execute(issue_document_table.insert().values(issue_id=issue.id, document_id=doc.id))
        return issue

    epic_issue = None
    if body.create_epic and body.epic and (body.epic.get("title") or "").strip():
        epic_issue = _new_issue(body.epic["title"], (body.epic.get("summary") or ""), "epic", "normal")

    # Story ACs become first-class AcceptanceCriterion rows (not just prose in the issue body),
    # each under a SpecSection linked to its story issue — so the plan's ACs are queryable +
    # verifiable (spec→AC→verify). Sections are appended after any existing spec-structure ones.
    existing_positions = [p for (p,) in db.query(SpecSection.position)
                          .filter(SpecSection.document_id == doc.id).all()]
    section_pos = (max(existing_positions) + 1) if existing_positions else 0

    created = []
    for s in body.stories:
        if not s.title.strip():
            continue
        issue = _new_issue(s.title, _story_body(s), "task", s.priority)
        if epic_issue is not None:
            try:
                issue_graph.set_parent(db, issue.id, epic_issue.id, created_by=current_user.id)
            except ValueError:
                pass
        _persist_story_acs(db, doc.id, issue, s, section_pos)
        section_pos += 1
        created.append({"number": issue.number, "title": issue.title})

    db.commit()
    return {
        "epic": ({"number": epic_issue.number, "title": epic_issue.title} if epic_issue else None),
        "issues": created,
        "created": len(created) + (1 if epic_issue else 0),
    }
