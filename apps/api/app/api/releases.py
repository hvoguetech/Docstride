"""Release API routes."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import datetime

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.release import Release, ReleaseState
from ..models.issue import Issue, IssueState
from ..models.reference import release_document_table
from ..models.document import Document
from ..services import release_seed
from ..services import release_rollup
from ..services.event_bus import event_bus
from ..schemas.release import (
    ReleaseCreate,
    ReleaseUpdate,
    ReleaseShip,
    ReleaseResponse,
    ReleaseListResponse,
    ReleaseAttachDocuments,
)

router = APIRouter()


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


@router.get("", response_model=ReleaseListResponse)
async def list_releases(
    owner: str,
    repo: str,
    state: Optional[str] = Query(None, pattern="^(planned|in_progress|released|cancelled|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List all releases in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    query = db.query(Release).filter(Release.repository_id == repository.id)

    # Filter by state
    if state and state != "all":
        query = query.filter(Release.state == state)

    releases = query.order_by(Release.created_at.desc()).all()

    # Add computed counts and progress for each release
    release_responses = []
    for release in releases:
        # Count issues by state
        issue_counts = db.query(
            Issue.state,
            func.count(Issue.id).label('count')
        )\
        .filter(Issue.release_id == release.id)\
        .group_by(Issue.state).all()

        counts_dict = {(state.value if hasattr(state, "value") else str(state)): count for state, count in issue_counts}
        open_count = counts_dict.get('open', 0)
        closed_count = counts_dict.get('closed', 0)
        total_count = open_count + closed_count

        progress = (closed_count / total_count * 100) if total_count > 0 else 0.0

        release_data = ReleaseResponse.from_orm(release)
        release_data.issue_count_open = open_count
        release_data.issue_count_closed = closed_count
        release_data.issue_count_total = total_count
        release_data.progress_percentage = round(progress, 2)

        release_responses.append(release_data)

    return ReleaseListResponse(
        releases=release_responses,
        total=len(release_responses)
    )


@router.post("", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
async def create_release(
    owner: str,
    repo: str,
    release_data: ReleaseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """Create a new release.

    Agents (X-API-Key) may create releases — a release is a planning container, an
    organizing action. Shipping a release (marking it released) stays human-only.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    # "Create from spec(s)": resolve the doc(s), seed the name from the first title when
    # the caller didn't supply one, then (below) seed the release from them.
    #   - spec_document_ids (multi) → ONE issue for the whole selection (New release from specs)
    #   - spec_document_id  (single) → one issue from that doc (Release from spec)
    multi = bool(release_data.spec_document_ids)
    wanted = (list(dict.fromkeys(release_data.spec_document_ids)) if multi
              else ([release_data.spec_document_id] if release_data.spec_document_id else []))
    documents = []
    if wanted:
        found = (
            db.query(Document)
            .filter(Document.id.in_(wanted), Document.repository_id == repository.id)
            .all()
        )
        if len(found) != len(wanted):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="One or more spec documents not found in this repository")
        by_id = {d.id: d for d in found}
        documents = [by_id[i] for i in wanted]  # preserve caller order

    name = (release_data.name or "").strip() or (documents[0].title if documents else None)
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A release name is required (or pass a spec document to seed it)")

    # Check if release name already exists
    existing = db.query(Release).filter(
        Release.repository_id == repository.id,
        Release.name == name
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Release with this name already exists"
        )

    release = Release(
        name=name,
        description=release_data.description,
        target_date=release_data.target_date,
        repository_id=repository.id,
    )
    db.add(release)
    db.flush()  # assign release.id before seeding from the spec(s)

    if multi and documents:
        release_seed.attach_documents_with_issue(
            db, release, documents, author_id=current_user.id)
    elif documents:
        release_seed.seed_release_from_spec(db, release, documents[0], author_id=current_user.id)

    db.commit()
    db.refresh(release)

    return ReleaseResponse.from_orm(release)


@router.get("/{release_id}", response_model=ReleaseResponse)
async def get_release(
    owner: str,
    repo: str,
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a release with detailed counts and progress."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id
    ).first()

    if not release:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Release not found"
        )

    # Count issues by state
    issue_counts = db.query(
        Issue.state,
        func.count(Issue.id).label('count')
    )\
    .filter(Issue.release_id == release.id)\
    .group_by(Issue.state).all()

    counts_dict = {(state.value if hasattr(state, "value") else str(state)): count for state, count in issue_counts}
    open_count = counts_dict.get('open', 0)
    closed_count = counts_dict.get('closed', 0)
    total_count = open_count + closed_count

    progress = (closed_count / total_count * 100) if total_count > 0 else 0.0

    release_data = ReleaseResponse.from_orm(release)
    release_data.issue_count_open = open_count
    release_data.issue_count_closed = closed_count
    release_data.issue_count_total = total_count
    release_data.progress_percentage = round(progress, 2)

    return release_data


@router.get("/{release_id}/requirements-coverage")
async def release_requirements_coverage(
    owner: str,
    repo: str,
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Requirements-coverage rollup for a release: the spec → test → merged map across
    every spec in the release's scope, plus one overall ``% enforced``. Advisory.

    Specs in scope = documents linked directly to the release, plus documents linked to
    any issue that belongs to the release."""
    from ..models.reference import issue_document_table
    from ..services import requirements_coverage

    repository = get_repository_or_404(owner, repo, db, current_user)
    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id,
    ).first()
    if not release:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")

    doc_ids: set = set()
    for (did,) in db.execute(
        release_document_table.select().with_only_columns(release_document_table.c.document_id)
        .where(release_document_table.c.release_id == release.id)
    ).all():
        doc_ids.add(did)
    issue_ids = [row[0] for row in db.query(Issue.id).filter(Issue.release_id == release.id).all()]
    if issue_ids:
        for (did,) in db.execute(
            issue_document_table.select().with_only_columns(issue_document_table.c.document_id)
            .where(issue_document_table.c.issue_id.in_(issue_ids))
        ).all():
            doc_ids.add(did)

    documents = (
        db.query(Document).filter(Document.id.in_(doc_ids)).all() if doc_ids else []
    )
    coverage = requirements_coverage.compute_coverage(db, repository.id, documents, detail=False)
    specs = sorted(coverage.values(), key=lambda c: (c["title"] or "").lower())
    summary = requirements_coverage.aggregate_summaries(c["summary"] for c in specs)
    return {
        "release_id": str(release.id),
        "name": release.name,
        "state": release.state.value if hasattr(release.state, "value") else release.state,
        "summary": summary,
        "specs": specs,
    }


@router.patch("/{release_id}", response_model=ReleaseResponse)
async def update_release(
    owner: str,
    repo: str,
    release_id: str,
    release_data: ReleaseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a release."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id
    ).first()

    if not release:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Release not found"
        )

    # Check for name conflicts if name is being changed
    if release_data.name and release_data.name != release.name:
        existing = db.query(Release).filter(
            Release.repository_id == repository.id,
            Release.name == release_data.name
        ).first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Release with this name already exists"
            )

    # Update fields
    update_dict = release_data.dict(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(release, field, value)

    db.commit()
    db.refresh(release)

    return ReleaseResponse.from_orm(release)


@router.post("/{release_id}/ship", response_model=ReleaseResponse)
async def ship_release(
    owner: str,
    repo: str,
    release_id: str,
    ship_data: ReleaseShip,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Ship a release (transition to released state)."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id
    ).first()

    if not release:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Release not found"
        )

    if release.state == ReleaseState.RELEASED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Release is already shipped"
        )

    if release.state == ReleaseState.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot ship a cancelled release"
        )

    # Release readiness gate: a release ships only when every issue assigned to it is
    # closed. Closing already enforces AC-met-with-evidence (the F16 close gate), so an
    # all-closed release transitively means every acceptance criterion was satisfied —
    # the release is the gated planning spine agents drain. `force` overrides.
    if not ship_data.force:
        open_issues = (
            db.query(Issue)
            .filter(Issue.release_id == release.id, Issue.state != IssueState.CLOSED)
            .order_by(Issue.number)
            .all()
        )
        if open_issues:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": (
                        f"Cannot ship: {len(open_issues)} issue(s) in this release are still "
                        f"open. Close them (acceptance criteria must be met) or ship with force=true."
                    ),
                    "reason": "release_not_ready",
                    "open_issues": [
                        {"number": i.number, "title": i.title, "status": i.status}
                        for i in open_issues
                    ],
                },
            )

    # Release CI gate (c6g.6, plan §7.2): both-rollup — the release-scoped run AND
    # every member issue's issue-scoped run must pass their required stages. In
    # 'block' mode a failure blocks the ship (force overrides); in 'annotate' mode
    # it is advisory and the ship proceeds.
    from ..models.ci import resolve_ci_gate_mode
    from ..services.ci_gate import evaluate_release_ci

    ci_eval = evaluate_release_ci(db, release)
    if not ci_eval["passed"] and resolve_ci_gate_mode(repository) == "block" and not ship_data.force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Cannot ship: release CI gate failed.",
                "reason": "release_ci_not_passed",
                "ci": ci_eval,
            },
        )

    # Transition to released state
    release.state = ReleaseState.RELEASED
    release.released_at = datetime.utcnow()

    db.commit()
    db.refresh(release)

    # Emit automation event so release_shipped rules fire.
    await event_bus.emit("release_shipped", {
        "release": {
            "id": str(release.id),
            "name": release.name,
            "state": str(release.state.value) if hasattr(release.state, "value") else str(release.state),
        },
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id), "name": repository.name},
    })

    return ReleaseResponse.from_orm(release)


@router.delete("/{release_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_release(
    owner: str,
    repo: str,
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a release."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id
    ).first()

    if not release:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Release not found"
        )

    # Clear release_id from any issues (they won't be deleted)
    db.query(Issue)\
        .filter(Issue.release_id == release.id)\
        .update({Issue.release_id: None})

    # Delete release
    db.delete(release)
    db.commit()


@router.get("/{release_id}/issues")
async def get_release_issues(
    owner: str,
    repo: str,
    release_id: str,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get all issues in a release."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id
    ).first()

    if not release:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Release not found"
        )

    query = db.query(Issue).filter(Issue.release_id == release.id)

    # Filter by state if specified
    if state and state != "all":
        query = query.filter(Issue.state == state)

    issues = query.order_by(Issue.updated_at.desc()).all()

    # Return using existing issue schema
    from ..schemas.issue import IssueResponse
    return [IssueResponse.from_orm(issue) for issue in issues]


class ReleaseAttachIssue(BaseModel):
    issue_number: int


def _get_release_or_404(repository, release_id: str, db: Session) -> Release:
    release = db.query(Release).filter(
        Release.id == release_id,
        Release.repository_id == repository.id,
    ).first()
    if not release:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")
    return release


@router.post("/{release_id}/issues", status_code=status.HTTP_201_CREATED)
async def add_issue_to_release(
    owner: str,
    repo: str,
    release_id: str,
    data: ReleaseAttachIssue,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Attach an issue (by number) to a release.

    Organizing action — agents (X-API-Key) may do this. Records a release_changed
    event on the issue's timeline for auditability.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)
    release = _get_release_or_404(repository, release_id, db)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == data.issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    if issue.release_id != release.id:
        old = str(issue.release_id) if issue.release_id else None
        issue.release_id = release.id
        db.commit()
        db.refresh(issue)
        try:
            from ..services import activity_log
            activity_log.record_event(
                db, "release_changed", issue=issue, repository_id=repository.id,
                actor=current_user.username, actor_id=current_user.id,
                old_value=old, new_value=str(release.id),
                comment=f"Added to release '{release.name}'",
            )
        except Exception:
            pass  # auditing is best-effort; never fail the attach on a log hiccup

    return {"status": "attached", "issue_number": issue.number, "release_id": str(release.id)}


@router.delete("/{release_id}/issues/{issue_number}")
async def remove_issue_from_release(
    owner: str,
    repo: str,
    release_id: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Detach an issue from a release (clears its release_id if it points here)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    release = _get_release_or_404(repository, release_id, db)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    if issue.release_id == release.id:
        issue.release_id = None
        db.commit()
        db.refresh(issue)
        try:
            from ..services import activity_log
            activity_log.record_event(
                db, "release_changed", issue=issue, repository_id=repository.id,
                actor=current_user.username, actor_id=current_user.id,
                old_value=str(release.id), new_value=None,
                comment=f"Removed from release '{release.name}'",
            )
        except Exception:
            pass

    return {"status": "detached", "issue_number": issue.number}


@router.post("/{release_id}/documents/{document_id}", status_code=status.HTTP_201_CREATED)
async def link_document_to_release(
    owner: str,
    repo: str,
    release_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a document to a release."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rel = db.query(Release).filter(Release.id == release_id, Release.repository_id == repository.id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    existing = db.execute(
        release_document_table.select().where(
            release_document_table.c.release_id == rel.id,
            release_document_table.c.document_id == doc.id,
        )
    ).first()
    if not existing:
        db.execute(release_document_table.insert().values(release_id=rel.id, document_id=doc.id))
        db.commit()
    return {"status": "linked", "release_id": str(rel.id), "document_id": str(doc.id)}


@router.get("/{release_id}/rollup")
async def get_release_rollup(
    owner: str,
    repo: str,
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The full release manifest — every issue with its linked PRs / commits / spec docs,
    plus flat aggregates. Backs the compliance/audit view and feeds release-notes."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rel = db.query(Release).filter(
        Release.id == release_id, Release.repository_id == repository.id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")
    return release_rollup.build_rollup(db, rel)


@router.get("/{release_id}/release-notes")
async def get_release_notes(
    owner: str,
    repo: str,
    release_id: str,
    polish: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Release notes (markdown), grouped by issue type. The deterministic version is the
    audit source of truth (`markdown`). With ``polish=true`` an LLM rewrites it into prose
    (`polished`), keeping the same facts/links; if the LLM is unavailable it degrades to the
    deterministic text and ``polished`` is null."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rel = db.query(Release).filter(
        Release.id == release_id, Release.repository_id == repository.id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")
    rollup = release_rollup.build_rollup(db, rel)
    markdown = release_rollup.render_release_notes_markdown(rollup)
    polished = None
    if polish:
        from ..services import llm_router
        polished = llm_router.complete(
            system=("You are a release-notes editor. Rewrite the given changelog into clear, "
                    "friendly release notes. Keep EVERY fact, issue number, and link exactly; "
                    "do not invent, drop, or reorder items across sections. Return markdown only."),
            user=markdown,
        )
    return {"format": "markdown", "markdown": markdown, "polished": polished}


@router.post("/{release_id}/attach-documents", status_code=status.HTTP_201_CREATED)
async def attach_documents_to_release(
    owner: str,
    repo: str,
    release_id: str,
    data: ReleaseAttachDocuments,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Attach multiple documents to a release at once. By default (``create_issue``) this
    also creates ONE issue representing the selection (bundling every doc, linked to all of
    them); set ``create_issue=false`` to just link the docs as references."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rel = db.query(Release).filter(
        Release.id == release_id, Release.repository_id == repository.id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")

    wanted = list(dict.fromkeys(data.document_ids))  # de-dupe, preserve order
    docs = (
        db.query(Document)
        .filter(Document.id.in_(wanted), Document.repository_id == repository.id)
        .all()
    )
    if len(docs) != len(wanted):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="One or more documents not found in this repository")
    # Preserve the caller's order (the .in_ query doesn't guarantee it).
    by_id = {d.id: d for d in docs}
    ordered = [by_id[i] for i in wanted]

    issue = None
    if data.create_issue:
        issue = release_seed.attach_documents_with_issue(
            db, rel, ordered, author_id=current_user.id, issue_title=data.issue_title)
    else:
        for doc in ordered:
            existing = db.execute(
                release_document_table.select().where(
                    release_document_table.c.release_id == rel.id,
                    release_document_table.c.document_id == doc.id,
                )
            ).first()
            if not existing:
                db.execute(release_document_table.insert().values(
                    release_id=rel.id, document_id=doc.id))
    db.commit()
    return {
        "release_id": str(rel.id),
        "linked_document_ids": [str(i) for i in wanted],
        "issue_number": issue.number if issue else None,
        "issue_id": str(issue.id) if issue else None,
    }


@router.delete("/{release_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_document_from_release(
    owner: str,
    repo: str,
    release_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a document from a release."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rel = db.query(Release).filter(Release.id == release_id, Release.repository_id == repository.id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")
    db.execute(
        release_document_table.delete().where(
            release_document_table.c.release_id == rel.id,
            release_document_table.c.document_id == document_id,
        )
    )
    db.commit()
