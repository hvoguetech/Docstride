"""Enhancements (change requests) on a document — file a change instead of forking a version (#110).

Why this exists
---------------
A document already has versions. Versions are a poor place to put a *proposal*: "v7" cannot say who
asked for the change, why, or — the part that matters most — whether it rewrites something the document
already says. Teams end up with near-duplicate versions and no single authoritative copy.

So: the document stays the ONE true master copy (``documents.current_revision_id``, never forked), and a
change is filed beside it as a ``DocumentEnhancement``. Every enhancement is classified against the
master the moment it is written (and re-classified whenever either side moves):

  * ``additive``  — it only introduces sections the master doesn't have.
  * ``modifying`` — it rewrites or removes sections that ALREADY exist. Flagged, with the per-section
    before/after in ``impact``, because this is the case a reviewer must actually look at.

Accepting an enhancement splices it into the master and writes exactly ONE new master revision, tagged
with the enhancement's ref. ``GET …/master`` then renders the master section by section with the
enhancements that authored each one — the master copy carrying links to its enhancements.

Who may do what
---------------
Several sessions — people and agents alike — can work the same document at once, so the rules are
asymmetric on purpose. Filing is cheap and safe; merging is not:

  file / edit / withdraw   the author of the proposal (agents included)
  reject                   anyone with EDIT rights on the document
  accept                   a HUMAN with EDIT rights, who did not write it — unless it is purely
                           additive, or they own the document

Filing never touches the master, so any number of parallel proposals is harmless. ``accept`` is the
only path that moves the document, and it is the one carrying every guard.

Mounted twice, because a document can be repo-bound or workspace-level:

  ``/repos/{owner}/{repo}/documents/{doc_id}/enhancements``   (repo_router)
  ``/workspaces/{slug}/documents/{doc_id}/enhancements``      (ws_router)

Both share one implementation; only the access gate differs. All detection/merge logic lives in
``services.doc_enhancements`` (pure functions), so this module is routing, auth, and persistence.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core import doc_access
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.document import (
    Document, DocumentEnhancement, DocumentRevision, ENHANCEMENT_STATUSES,
)
from ..models.user import User
from ..services import doc_enhancements as de
from ..core.actors import acts_as_agent

repo_router = APIRouter()
ws_router = APIRouter()

# Statuses that still allow the proposal to be edited or decided on.
_OPEN = "open"
_DECIDED = ("accepted", "rejected", "withdrawn")


# ── schemas ───────────────────────────────────────────────────────────────────


class EnhancementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    # The markdown the master should carry. May be a bare body (paired with ``target_section``), or
    # one/more self-describing ``## Heading`` sections.
    proposed_text: str = Field(default="", max_length=200_000)
    # Rationale — the "why". Never merged into the master.
    body: Optional[str] = Field(default=None, max_length=20_000)
    # An existing master section this change targets: its key ("overview") or its heading ("## Overview").
    target_section: Optional[str] = Field(default=None, max_length=255)
    # Master section keys to DROP. Always makes the enhancement 'modifying'.
    removed_sections: List[str] = Field(default_factory=list)


class EnhancementUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    proposed_text: Optional[str] = Field(default=None, max_length=200_000)
    body: Optional[str] = Field(default=None, max_length=20_000)
    target_section: Optional[str] = Field(default=None, max_length=255)
    removed_sections: Optional[List[str]] = None


class DecisionRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=2000)
    # Accept anyway when the master has moved on under the sections this proposal touches. Off by
    # default so a stale proposal cannot silently overwrite someone else's edit.
    force: bool = False


class EnhancementResponse(BaseModel):
    id: str
    document_id: str
    number: int
    ref: str
    title: str
    body: Optional[str]
    proposed_text: str
    target_section_key: Optional[str]
    removed_sections: List[str] = []
    status: str
    kind: Optional[str]
    impact: List[dict] = []
    impacted_keys: List[str] = []
    modified_keys: List[str] = []
    added_keys: List[str] = []
    # True when it rewrites/removes text the master already has — the "changes an existing portion" flag.
    touches_existing: bool = False
    # Section keys the master changed since this was written (empty = still in sync).
    drifted_keys: List[str] = []
    is_stale: bool = False
    base_revision_number: Optional[int]
    applied_revision_number: Optional[int]
    author_username: Optional[str]
    decided_by_username: Optional[str]
    decision_note: Optional[str]
    created_at: Optional[str]
    updated_at: Optional[str]


class ImpactPreviewResponse(BaseModel):
    """Dry-run classification — what filing this proposal WOULD do, without creating anything."""
    kind: str
    sections: List[dict] = []
    touched_keys: List[str] = []
    modified_keys: List[str] = []
    added_keys: List[str] = []
    touches_existing: bool = False
    target_section_key: Optional[str] = None
    normalized_text: str = ""


class MasterSection(BaseModel):
    key: str
    heading: str
    level: int
    body: str
    enhancements: List[dict] = []


class MasterCopyResponse(BaseModel):
    """The true master copy, with each section linked to the enhancements that authored it."""
    document_id: str
    title: str
    revision_id: Optional[str]
    revision_number: Optional[int]
    content_text: str
    sections: List[MasterSection] = []
    # Accepted enhancements whose sections no longer exist in the master (renamed or removed later) —
    # surfaced rather than dropped, so the master's history never quietly lies.
    unanchored_enhancements: List[dict] = []
    open_count: int = 0
    accepted_count: int = 0


# ── access gates ──────────────────────────────────────────────────────────────


def _repo_doc(owner: str, repo: str, doc_id: str, db: Session, current_user: User,
              *, need_edit: bool = False) -> Document:
    """Repo-scoped gate, mirroring how every other repo document endpoint resolves access:
    ``_resolve_doc_for_read`` for reads (repo member, a reviewer on the doc, or a viewer/editor
    share grantee) and ``doc_access.ensure_doc_write`` on top for writes, which is what turns a
    read-only share grantee away from the merge button.

    (Imported lazily — ``documents`` is a heavy module and importing it at module scope would make
    the router graph circular.)"""
    from .documents import _resolve_doc_for_read
    repository, doc = _resolve_doc_for_read(owner, repo, doc_id, db, current_user)
    if need_edit:
        doc_access.ensure_doc_write(db, repository, doc, current_user)
    return doc


def _ws_doc(slug: str, doc_id: str, db: Session, current_user: User, *, need_edit: bool = False) -> Document:
    """Workspace-scoped gate — reuses the workspace document auth model (manager / author / FGA)."""
    from .workspace_scoped import _ws_doc_or_403
    _workspace, doc = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=need_edit)
    return doc


def _require_author(eh: DocumentEnhancement, current_user: User, verb: str) -> None:
    """A pending proposal belongs to whoever wrote it. Anyone else with edit rights can reject it —
    but nobody may silently rewrite someone else's proposal, which would let an approved-looking
    change carry content its author never proposed."""
    if eh.author_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Only the author of {eh.ref} can {verb} it.")


def _require_human(current_user: User) -> None:
    """Merging into the master copy is an accountability act. Agents propose; humans decide.
    Mirrors ``documents._require_human`` on the spec-approval gate."""
    if acts_as_agent(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accountability action: only a human can accept an enhancement into the master copy",
        )


def _guard_self_approval(document: Document, eh: DocumentEnhancement, current_user: User,
                         kind: str) -> None:
    """Nobody merges their own rewrite of existing text without a second pair of eyes.

    Purely additive proposals are exempt (they take nothing away, and blocking them would stall
    the common case), and so is the document's owner — on their own document they are the final
    authority, which is what keeps a single-author document workable."""
    if eh.author_id != current_user.id:
        return
    if kind != de.KIND_MODIFYING:
        return
    if document.author_id == current_user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(f"{eh.ref} rewrites existing sections and you filed it — someone else with edit "
                "access, or the document owner, has to accept it."))


# ── helpers ───────────────────────────────────────────────────────────────────


def _rev_text(db: Session, rev_id) -> str:
    if not rev_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == rev_id).first()
    return (rev.content_text if rev else "") or ""


def _master_text(db: Session, document: Document) -> str:
    """The master body. Deliberately the CURRENT revision, never the working draft — an enhancement is
    filed against what the document authoritatively says today."""
    return _rev_text(db, document.current_revision_id)


def _get_or_404(db: Session, document: Document, enhancement_id: str) -> DocumentEnhancement:
    eh = db.query(DocumentEnhancement).filter(
        DocumentEnhancement.id == enhancement_id,
        DocumentEnhancement.document_id == document.id).first()
    if not eh:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Enhancement not found")
    return eh


def _classify(db: Session, document: Document, eh: DocumentEnhancement) -> dict:
    """The enhancement's impact against the CURRENT master. Read-only — never touches the row.

    Recomputed on every read rather than trusted from the row, because the master moves under open
    proposals: a stale 'additive' badge on something that now collides would be worse than no badge.
    Decided enhancements are the exception — their stored impact IS the record of what was decided,
    so it is replayed verbatim."""
    if eh.status in _DECIDED:
        stored = eh.impact or []
        return {
            "kind": eh.kind or de.KIND_NO_CHANGE,
            "sections": stored,
            "touched_keys": list(eh.impacted_keys or []),
            "modified_keys": [s["key"] for s in stored
                              if s.get("status") in (de.STATUS_MODIFIED, de.STATUS_REMOVED)],
            "added_keys": [s["key"] for s in stored if s.get("status") == de.STATUS_ADDED],
        }
    master = _master_text(db, document)
    normalized = de.normalize_proposal(
        title=eh.title, proposed_text=eh.proposed_text or "", master_md=master,
        target_key=eh.target_section_key,
    )
    return de.detect_impact(master, normalized, eh.removed_sections or [])


def _store_classification(eh: DocumentEnhancement, result: dict) -> dict:
    """Cache the verdict on the row — done only where the caller is already writing (create, edit,
    decide), so a plain GET never turns into a write."""
    eh.kind = result["kind"]
    eh.impact = result["sections"]
    eh.impacted_keys = result["touched_keys"]
    return result


def _serialize(db: Session, document: Document, eh: DocumentEnhancement) -> EnhancementResponse:
    result = _classify(db, document, eh)
    drifted: List[str] = []
    if eh.status == _OPEN and eh.base_revision_id and eh.base_revision_id != document.current_revision_id:
        drifted = de.drifted_keys(
            _rev_text(db, eh.base_revision_id), _master_text(db, document),
            [k for k in (result["modified_keys"] or [])],
        )
    return EnhancementResponse(
        id=str(eh.id),
        document_id=str(eh.document_id),
        number=eh.number,
        ref=eh.ref,
        title=eh.title,
        body=eh.body,
        proposed_text=eh.proposed_text or "",
        target_section_key=eh.target_section_key,
        removed_sections=list(eh.removed_sections or []),
        status=eh.status,
        kind=eh.kind,
        impact=result["sections"],
        impacted_keys=result["touched_keys"],
        modified_keys=result["modified_keys"],
        added_keys=result["added_keys"],
        touches_existing=bool(result["modified_keys"]),
        drifted_keys=drifted,
        is_stale=bool(drifted),
        base_revision_number=eh.base_revision_number,
        applied_revision_number=eh.applied_revision_number,
        author_username=getattr(eh.author, "username", None),
        decided_by_username=getattr(eh.decided_by, "username", None),
        decision_note=eh.decision_note,
        created_at=eh.created_at.isoformat() if eh.created_at else None,
        updated_at=eh.updated_at.isoformat() if eh.updated_at else None,
    )


def _reindex(db: Session, document: Document) -> None:
    """Post-merge pipeline: rebuild retrieval chunks and re-run decomposition/scoring/embedding. All
    best-effort — a background indexer being down must never fail an accepted change."""
    try:
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass


def _schedule_post_merge(document_id) -> None:
    try:
        from .documents import (_schedule_spec_extraction, _schedule_spec_scoring,
                                _schedule_spec_structure, _schedule_doc_embedding)
        _schedule_spec_extraction(document_id)
        _schedule_spec_scoring(document_id)
        _schedule_spec_structure(document_id)
        _schedule_doc_embedding(document_id)
    except Exception:  # pragma: no cover
        pass


# ── core operations (shared by both routers) ──────────────────────────────────


def _list_enhancements(db: Session, document: Document, status_filter: Optional[str]) -> List[EnhancementResponse]:
    q = db.query(DocumentEnhancement).filter(DocumentEnhancement.document_id == document.id)
    if status_filter:
        wanted = [s.strip() for s in status_filter.split(",") if s.strip()]
        bad = [s for s in wanted if s not in ENHANCEMENT_STATUSES]
        if bad:
            raise HTTPException(status_code=400, detail=f"Unknown status: {', '.join(bad)}")
        q = q.filter(DocumentEnhancement.status.in_(wanted))
    rows = q.order_by(DocumentEnhancement.number.desc()).all()
    return [_serialize(db, document, eh) for eh in rows]


def _create_enhancement(
    db: Session, document: Document, current_user: User, data: EnhancementCreate,
) -> EnhancementResponse:
    if not (data.proposed_text or "").strip() and not data.removed_sections:
        raise HTTPException(
            status_code=400,
            detail="An enhancement needs proposed content, or at least one section to remove.")
    master = _master_text(db, document)
    target_key = de.resolve_target(master, data.target_section)
    if data.target_section and not target_key:
        raise HTTPException(
            status_code=400,
            detail=f"No section '{data.target_section}' in the master copy of this document.")
    unknown = [k for k in (data.removed_sections or []) if not de.resolve_target(master, k)]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot remove section(s) the master does not have: {', '.join(unknown)}")

    next_number = (db.query(func.max(DocumentEnhancement.number))
                   .filter(DocumentEnhancement.document_id == document.id).scalar() or 0) + 1
    eh = DocumentEnhancement(
        document_id=document.id,
        number=next_number,
        title=data.title.strip(),
        body=(data.body or None),
        proposed_text=(data.proposed_text or ""),
        target_section_key=target_key,
        removed_sections=[de.resolve_target(master, k) for k in (data.removed_sections or [])],
        status=_OPEN,
        base_revision_id=document.current_revision_id,
        base_revision_number=_current_revision_number(db, document),
        author_id=current_user.id,
    )
    db.add(eh)
    db.flush()
    _store_classification(eh, _classify(db, document, eh))
    db.commit()
    db.refresh(eh)
    return _serialize(db, document, eh)


def _current_revision_number(db: Session, document: Document) -> Optional[int]:
    if not document.current_revision_id:
        return None
    rev = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.current_revision_id).first()
    return rev.revision_number if rev else None


def _update_enhancement(
    db: Session, document: Document, eh: DocumentEnhancement, current_user: User,
    data: EnhancementUpdate,
) -> EnhancementResponse:
    if eh.status != _OPEN:
        raise HTTPException(
            status_code=409,
            detail=f"{eh.ref} is {eh.status} — a decided enhancement is a record and cannot be edited.")
    _require_author(eh, current_user, "edit")
    master = _master_text(db, document)
    patch = data.model_dump(exclude_unset=True)
    if "title" in patch and patch["title"]:
        eh.title = patch["title"].strip()
    if "body" in patch:
        eh.body = patch["body"] or None
    if "proposed_text" in patch:
        eh.proposed_text = patch["proposed_text"] or ""
    if "target_section" in patch:
        target = patch["target_section"]
        key = de.resolve_target(master, target) if target else None
        if target and not key:
            raise HTTPException(status_code=400,
                                detail=f"No section '{target}' in the master copy of this document.")
        eh.target_section_key = key
    if "removed_sections" in patch:
        keys = []
        for k in patch["removed_sections"] or []:
            resolved = de.resolve_target(master, k)
            if not resolved:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot remove section the master does not have: {k}")
            keys.append(resolved)
        eh.removed_sections = keys
    # Re-basing on edit is deliberate: the author has just looked at today's master.
    eh.base_revision_id = document.current_revision_id
    eh.base_revision_number = _current_revision_number(db, document)
    _store_classification(eh, _classify(db, document, eh))
    db.commit()
    db.refresh(eh)
    return _serialize(db, document, eh)


def _accept_enhancement(
    db: Session, document: Document, eh: DocumentEnhancement, current_user: User, body: DecisionRequest,
) -> EnhancementResponse:
    """Splice the proposal into the master and write ONE new master revision.

    The master copy is the thing being protected here, so this is the only path that lets an enhancement
    change it, and every guard on that path lives in one place. It refuses when:

      * the caller is an agent — agents propose, humans decide (``_require_human``);
      * the caller filed it themselves and it rewrites existing text (``_guard_self_approval``);
      * the document is locked — frozen after approval; unlocking is a deliberate, logged act;
      * the proposal is a no-op;
      * the master drifted under the sections it rewrites (pass ``force`` once you have looked).

    Edit rights are enforced a layer up, by the route's access gate."""
    if eh.status != _OPEN:
        raise HTTPException(status_code=409, detail=f"{eh.ref} is already {eh.status}.")
    _require_human(current_user)
    if getattr(document, "is_locked", False):
        raise HTTPException(
            status_code=423,
            detail="Document is locked — unlock the master copy to accept an enhancement into it.")

    master = _master_text(db, document)
    normalized = de.normalize_proposal(
        title=eh.title, proposed_text=eh.proposed_text or "", master_md=master,
        target_key=eh.target_section_key,
    )
    result = de.detect_impact(master, normalized, eh.removed_sections or [])
    if result["kind"] == de.KIND_NO_CHANGE:
        raise HTTPException(
            status_code=409,
            detail=f"{eh.ref} proposes nothing the master doesn't already say — reject or edit it.")
    # Checked against the FRESH classification, not the stored one: an author cannot file something
    # additive, wait for the master to move under it, and self-accept what is now a rewrite.
    _guard_self_approval(document, eh, current_user, result["kind"])

    if not body.force and eh.base_revision_id and eh.base_revision_id != document.current_revision_id:
        drifted = de.drifted_keys(_rev_text(db, eh.base_revision_id), master, result["modified_keys"])
        if drifted:
            raise HTTPException(
                status_code=409,
                detail=("The master changed under this enhancement since it was written "
                        f"({', '.join(drifted)}). Re-check it, then accept with force=true."))

    merged = de.apply_to_master(master, normalized, eh.removed_sections or [])
    max_rev = (db.query(func.max(DocumentRevision.revision_number))
               .filter(DocumentRevision.document_id == document.id).scalar() or 0)
    summary = f"{eh.ref}: {eh.title}"[:500]
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        editor_id=current_user.id,
        title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": merged},
        content_html="",
        content_text=merged,
        summary=summary,
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id

    eh.status = "accepted"
    # Freeze the impact as merged — this is the record the master's provenance renders from.
    _store_classification(eh, result)
    eh.applied_revision_id = revision.id
    eh.applied_revision_number = revision.revision_number
    eh.decided_by_id = current_user.id
    eh.decided_at = func.now()
    eh.decision_note = (body.note or None)

    _reindex(db, document)
    db.commit()
    db.refresh(eh)
    _schedule_post_merge(document.id)
    return _serialize(db, document, eh)


def _decide_enhancement(
    db: Session, document: Document, eh: DocumentEnhancement, current_user: User,
    body: DecisionRequest, new_status: str,
) -> EnhancementResponse:
    """Close a proposal WITHOUT touching the master (reject / withdraw). Kept, never deleted — what was
    asked for and turned down is part of the document's record."""
    if eh.status != _OPEN:
        raise HTTPException(status_code=409, detail=f"{eh.ref} is already {eh.status}.")
    _store_classification(eh, _classify(db, document, eh))  # freeze the impact as decided
    eh.status = new_status
    eh.decided_by_id = current_user.id
    eh.decided_at = func.now()
    eh.decision_note = (body.note or None)
    db.commit()
    db.refresh(eh)
    return _serialize(db, document, eh)


def _preview_impact(db: Session, document: Document, data: EnhancementCreate) -> ImpactPreviewResponse:
    master = _master_text(db, document)
    target_key = de.resolve_target(master, data.target_section)
    if data.target_section and not target_key:
        raise HTTPException(
            status_code=400,
            detail=f"No section '{data.target_section}' in the master copy of this document.")
    removed = [k for k in (de.resolve_target(master, k) for k in (data.removed_sections or [])) if k]
    normalized = de.normalize_proposal(
        title=data.title, proposed_text=data.proposed_text or "", master_md=master, target_key=target_key,
    )
    result = de.detect_impact(master, normalized, removed)
    return ImpactPreviewResponse(
        kind=result["kind"],
        sections=result["sections"],
        touched_keys=result["touched_keys"],
        modified_keys=result["modified_keys"],
        added_keys=result["added_keys"],
        touches_existing=bool(result["modified_keys"]),
        target_section_key=target_key,
        normalized_text=normalized,
    )


def _master_copy(db: Session, document: Document) -> MasterCopyResponse:
    master = _master_text(db, document)
    rows = (db.query(DocumentEnhancement)
            .filter(DocumentEnhancement.document_id == document.id)
            .order_by(DocumentEnhancement.number.asc()).all())
    accepted = [e for e in rows if e.status == "accepted"]
    applied = [{
        "id": str(e.id), "ref": e.ref, "number": e.number, "title": e.title, "kind": e.kind,
        "applied_revision_number": e.applied_revision_number,
        "author_username": getattr(e.author, "username", None),
        "decided_at": e.decided_at.isoformat() if e.decided_at else None,
        # Authorship = the sections it added or rewrote. A section it DELETED is not a section it
        # authored, so removals never appear here (and never show up as a dangling link).
        "keys": [s["key"] for s in (e.impact or [])
                 if s.get("status") in (de.STATUS_ADDED, de.STATUS_MODIFIED)],
    } for e in accepted]
    prov = de.master_provenance(master, applied)
    rev_num = _current_revision_number(db, document)
    return MasterCopyResponse(
        document_id=str(document.id),
        title=document.title,
        revision_id=str(document.current_revision_id) if document.current_revision_id else None,
        revision_number=rev_num,
        content_text=master,
        sections=[MasterSection(**s) for s in prov["sections"]],
        unanchored_enhancements=prov["unanchored"],
        open_count=sum(1 for e in rows if e.status == _OPEN),
        accepted_count=len(accepted),
    )


# ── repo-scoped routes ────────────────────────────────────────────────────────


@repo_router.get("/{doc_id}/enhancements", response_model=List[EnhancementResponse])
async def list_repo_enhancements(
    owner: str, repo: str, doc_id: str,
    status_filter: Optional[str] = Query(None, alias="status",
                                         description="Comma-separated: open, accepted, rejected, withdrawn"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Enhancements filed against this document, newest first, each with its detected impact."""
    return _list_enhancements(db, _repo_doc(owner, repo, doc_id, db, current_user), status_filter)


@repo_router.post("/{doc_id}/enhancements", response_model=EnhancementResponse,
                  status_code=status.HTTP_201_CREATED)
async def create_repo_enhancement(
    owner: str, repo: str, doc_id: str, data: EnhancementCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """File a change request against the master copy. The master is untouched — the response says
    whether this rewrites existing sections (``touches_existing``) and exactly which ones."""
    return _create_enhancement(db, _repo_doc(owner, repo, doc_id, db, current_user), current_user, data)


@repo_router.post("/{doc_id}/enhancements/preview", response_model=ImpactPreviewResponse)
async def preview_repo_enhancement(
    owner: str, repo: str, doc_id: str, data: EnhancementCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Dry-run: classify a draft proposal against the master without filing it (live editor feedback)."""
    return _preview_impact(db, _repo_doc(owner, repo, doc_id, db, current_user), data)


@repo_router.get("/{doc_id}/enhancements/{enhancement_id}", response_model=EnhancementResponse)
async def get_repo_enhancement(
    owner: str, repo: str, doc_id: str, enhancement_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _repo_doc(owner, repo, doc_id, db, current_user)
    return _serialize(db, document, _get_or_404(db, document, enhancement_id))


@repo_router.patch("/{doc_id}/enhancements/{enhancement_id}", response_model=EnhancementResponse)
async def update_repo_enhancement(
    owner: str, repo: str, doc_id: str, enhancement_id: str, data: EnhancementUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _repo_doc(owner, repo, doc_id, db, current_user)
    return _update_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, data)


@repo_router.post("/{doc_id}/enhancements/{enhancement_id}/accept", response_model=EnhancementResponse)
async def accept_repo_enhancement(
    owner: str, repo: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Merge the enhancement into the master copy as one new revision, linked back to this enhancement."""
    document = _repo_doc(owner, repo, doc_id, db, current_user, need_edit=True)
    return _accept_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, body or DecisionRequest())


@repo_router.post("/{doc_id}/enhancements/{enhancement_id}/reject", response_model=EnhancementResponse)
async def reject_repo_enhancement(
    owner: str, repo: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _repo_doc(owner, repo, doc_id, db, current_user, need_edit=True)
    return _decide_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, body or DecisionRequest(), "rejected")


@repo_router.post("/{doc_id}/enhancements/{enhancement_id}/withdraw", response_model=EnhancementResponse)
async def withdraw_repo_enhancement(
    owner: str, repo: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _repo_doc(owner, repo, doc_id, db, current_user)
    eh = _get_or_404(db, document, enhancement_id)
    _require_author(eh, current_user, "withdraw")
    return _decide_enhancement(db, document, eh, current_user, body or DecisionRequest(), "withdrawn")


@repo_router.get("/{doc_id}/master", response_model=MasterCopyResponse)
async def repo_master_copy(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """The one true master copy, section by section, with the enhancements that authored each section."""
    return _master_copy(db, _repo_doc(owner, repo, doc_id, db, current_user))


# ── workspace-scoped routes ───────────────────────────────────────────────────


@ws_router.get("/documents/{doc_id}/enhancements", response_model=List[EnhancementResponse])
async def list_ws_enhancements(
    slug: str, doc_id: str,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    return _list_enhancements(db, _ws_doc(slug, doc_id, db, current_user), status_filter)


@ws_router.post("/documents/{doc_id}/enhancements", response_model=EnhancementResponse,
                status_code=status.HTTP_201_CREATED)
async def create_ws_enhancement(
    slug: str, doc_id: str, data: EnhancementCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    return _create_enhancement(db, _ws_doc(slug, doc_id, db, current_user), current_user, data)


@ws_router.post("/documents/{doc_id}/enhancements/preview", response_model=ImpactPreviewResponse)
async def preview_ws_enhancement(
    slug: str, doc_id: str, data: EnhancementCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    return _preview_impact(db, _ws_doc(slug, doc_id, db, current_user), data)


@ws_router.get("/documents/{doc_id}/enhancements/{enhancement_id}", response_model=EnhancementResponse)
async def get_ws_enhancement(
    slug: str, doc_id: str, enhancement_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _ws_doc(slug, doc_id, db, current_user)
    return _serialize(db, document, _get_or_404(db, document, enhancement_id))


@ws_router.patch("/documents/{doc_id}/enhancements/{enhancement_id}", response_model=EnhancementResponse)
async def update_ws_enhancement(
    slug: str, doc_id: str, enhancement_id: str, data: EnhancementUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _ws_doc(slug, doc_id, db, current_user)
    return _update_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, data)


@ws_router.post("/documents/{doc_id}/enhancements/{enhancement_id}/accept",
                response_model=EnhancementResponse)
async def accept_ws_enhancement(
    slug: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _ws_doc(slug, doc_id, db, current_user, need_edit=True)
    return _accept_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, body or DecisionRequest())


@ws_router.post("/documents/{doc_id}/enhancements/{enhancement_id}/reject",
                response_model=EnhancementResponse)
async def reject_ws_enhancement(
    slug: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _ws_doc(slug, doc_id, db, current_user, need_edit=True)
    return _decide_enhancement(db, document, _get_or_404(db, document, enhancement_id),
                               current_user, body or DecisionRequest(), "rejected")


@ws_router.post("/documents/{doc_id}/enhancements/{enhancement_id}/withdraw",
                response_model=EnhancementResponse)
async def withdraw_ws_enhancement(
    slug: str, doc_id: str, enhancement_id: str, body: Optional[DecisionRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    document = _ws_doc(slug, doc_id, db, current_user)
    eh = _get_or_404(db, document, enhancement_id)
    _require_author(eh, current_user, "withdraw")
    return _decide_enhancement(db, document, eh, current_user, body or DecisionRequest(), "withdrawn")


@ws_router.get("/documents/{doc_id}/master", response_model=MasterCopyResponse)
async def ws_master_copy(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    return _master_copy(db, _ws_doc(slug, doc_id, db, current_user))
