"""Locate — cross-artifact search (atlas #394, epic #393).

One natural-language query, fanned across the three lanes and stitched via the real link graph:
  • DEFINED     — spec matches (DocumentChunk content), grouped by document.
  • TRACKED     — issues matching the text, each stitched to the specs it's linked to
                  (issue_document_table) + its PRs (LinkedPullRequest) + commits (LinkedCommit).
  • IMPLEMENTED — code matches (code_index hybrid search: FTS + pgvector).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, DocumentChunk, SpecSection, AcceptanceCriterion
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.linked_commit import LinkedCommit
from ..models.reference import issue_document_table
from ..services import code_index

router = APIRouter()


def _repo_or_404(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


def _snippet(text: str, q: str, width: int = 160) -> str:
    t = (text or "").replace("\n", " ")
    i = t.lower().find(q.lower())
    if i < 0:
        return t[:width].strip()
    start = max(0, i - 40)
    return ("…" if start else "") + t[start:start + width].strip() + "…"


@router.get("/locate")
async def locate(
    owner: str, repo: str,
    q: str = Query(..., min_length=2, description="What to locate (functionality, feature, term)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Find where a functionality is defined (spec), tracked (issue → PR/commit), and implemented (code)."""
    repository = _repo_or_404(owner, repo, db, current_user)
    like = f"%{q.strip()}%"

    # DEFINED — spec chunk matches, deduped to distinct documents (with the nearest heading + snippet).
    specs: list[dict] = []
    seen_docs: set = set()
    for doc_id, heading, content, title in (
        db.query(DocumentChunk.document_id, DocumentChunk.heading, DocumentChunk.content, Document.title)
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(Document.repository_id == repository.id, DocumentChunk.content.ilike(like))
        .order_by(DocumentChunk.chunk_index)
        .limit(40).all()
    ):
        if doc_id in seen_docs:
            continue
        seen_docs.add(doc_id)
        specs.append({"id": str(doc_id), "title": title or "Untitled", "heading": heading, "snippet": _snippet(content, q)})
        if len(specs) >= 6:
            break

    # TRACKED — matching issues stitched to their specs + PRs + commits.
    issues: list[dict] = []
    for iss in (
        db.query(Issue)
        .filter(Issue.repository_id == repository.id, or_(Issue.title.ilike(like), Issue.body.ilike(like)))
        .order_by(Issue.updated_at.desc())
        .limit(8).all()
    ):
        doc_ids = [r[0] for r in db.query(issue_document_table.c.document_id)
                   .filter(issue_document_table.c.issue_id == iss.id).all()]
        linked_specs = (
            [{"id": str(i), "title": t or "Untitled"} for i, t in
             db.query(Document.id, Document.title).filter(Document.id.in_(doc_ids)).all()]
            if doc_ids else []
        )
        prs = [{"number": p.github_pr_number, "url": p.github_pr_url, "state": p.state}
               for p in db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == iss.id).all()]
        commits = [{"sha": (c.commit_sha or "")[:10], "url": c.commit_url}
                   for c in db.query(LinkedCommit).filter(LinkedCommit.issue_id == iss.id).all()]
        issues.append({
            "number": iss.number, "title": iss.title,
            "state": iss.state.value if hasattr(iss.state, "value") else str(iss.state),
            "specs": linked_specs, "prs": prs, "commits": commits,
        })

    # IMPLEMENTED — hybrid code search (FTS + pgvector when embeddings exist).
    code = code_index.search(db, query=q, repository_id=repository.id, limit=8)

    return {"query": q, "specs": specs, "issues": issues, "code": code}


def _issue_specs_with_sections(db: Session, iss: Issue) -> list[dict]:
    """The specs an issue belongs to — via issue_document_table AND spec sections that implement it
    (SpecSection.linked_issue_id) — each with those sections' acceptance criteria."""
    doc_ids: set = {r[0] for r in db.query(issue_document_table.c.document_id)
                    .filter(issue_document_table.c.issue_id == iss.id).all()}
    sections_by_doc: dict = {}
    for sec in db.query(SpecSection).filter(SpecSection.linked_issue_id == iss.id).all():
        doc_ids.add(sec.document_id)
        acs = db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id == sec.id).all()
        sections_by_doc.setdefault(sec.document_id, []).append({
            "title": sec.title,
            "acs": [{"ref": a.ref, "description": a.description} for a in acs],
        })
    out = []
    if doc_ids:
        for d in db.query(Document.id, Document.title).filter(Document.id.in_(doc_ids)).all():
            out.append({"id": str(d[0]), "title": d[1] or "Untitled", "sections": sections_by_doc.get(d[0], [])})
    return out


def _resolve_ref(db: Session, repository: Repository, ref: str):
    """Map a code path / PR# / commit SHA to the issue ids that own it. Returns (kind, issue_ids)."""
    r = ref.strip()
    # PR: "#88", "PR 88", "pr#88", or a bare number.
    m = re.match(r"^(?:pr\s*#?\s*|#)?(\d+)$", r, re.IGNORECASE)
    if m:
        n = int(m.group(1))
        ids = {p.issue_id for p in db.query(LinkedPullRequest)
               .filter(LinkedPullRequest.github_pr_number == n).all()}
        # Also allow it to be an issue number directly.
        iss = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == n).first()
        if iss:
            ids.add(iss.id)
        return ("pr" if ids else "unknown"), ids
    # Commit SHA: 7–40 hex chars.
    if re.match(r"^[0-9a-f]{7,40}$", r, re.IGNORECASE):
        ids = {c.issue_id for c in db.query(LinkedCommit)
               .filter(LinkedCommit.commit_sha.ilike(f"{r}%")).all()}
        return ("commit" if ids else "unknown"), ids
    # Otherwise treat as a file path — no direct issue link exists.
    return "file", set()


@router.get("/reverse-lookup")
async def reverse_lookup(
    owner: str, repo: str,
    ref: str = Query(..., min_length=1, description="A PR number (#88), commit SHA, or file path"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Given a PR/commit/file, resolve the owning work — the issue(s), and through them the spec
    sections + acceptance criteria they implement ("why does this exist")."""
    repository = _repo_or_404(owner, repo, db, current_user)
    kind, issue_ids = _resolve_ref(db, repository, ref)

    issues = []
    if issue_ids:
        for iss in db.query(Issue).filter(
            Issue.id.in_(issue_ids), Issue.repository_id == repository.id,
        ).all():
            prs = [{"number": p.github_pr_number, "url": p.github_pr_url}
                   for p in db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == iss.id).all()]
            commits = [{"sha": (c.commit_sha or "")[:10], "url": c.commit_url}
                       for c in db.query(LinkedCommit).filter(LinkedCommit.issue_id == iss.id).all()]
            issues.append({
                "number": iss.number, "title": iss.title,
                "state": iss.state.value if hasattr(iss.state, "value") else str(iss.state),
                "specs": _issue_specs_with_sections(db, iss),
                "prs": prs, "commits": commits,
            })

    note = None
    if kind == "file":
        note = "No direct spec/issue link is stored for a file. Use Locate (search by functionality) to find the owning spec/issue."
    elif not issues:
        note = "No linked issue found for that reference."
    # For a file, surface where it is in the code index (confirming it's indexed).
    code = code_index.search(db, query=ref, repository_id=repository.id, limit=5) if kind == "file" else []
    return {"ref": ref, "kind": kind, "issues": issues, "code": code, "note": note}
