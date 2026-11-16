"""Version labels + custom stages for documents (see models/document_lifecycle.py).

Shared by the repo- and workspace-scoped routes. Defaults are seeded lazily the first time a workspace
lists its labels/stages, so existing workspaces need no backfill.
"""

from __future__ import annotations

import re
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.document_lifecycle import (
    DEFAULT_LABELS, DEFAULT_STAGES, PHASE_READINESS, PHASES, READINESS_PHASE,
    DocumentStage, DocumentVersionLabel, VersionLabel,
)
from ..core.actors import acts_as_agent
from . import activity_log

_KEY = re.compile(r"[^a-z0-9]+")


def slug_key(value: str) -> str:
    k = _KEY.sub("-", (value or "").strip().lower()).strip("-")
    if not k:
        raise HTTPException(status_code=422, detail="A name is required")
    return k[:40]


def doc_workspace_id(db: Session, doc: Document):
    """The workspace a document belongs to (its own, else its project's)."""
    if doc.workspace_id:
        return doc.workspace_id
    if doc.repository_id:
        from ..models.repository import Repository
        return db.query(Repository.workspace_id).filter(Repository.id == doc.repository_id).scalar()
    return None


def _is_agent(user) -> bool:
    return acts_as_agent(user)


# ── version labels ─────────────────────────────────────────────────────────────


def list_labels(db: Session, workspace_id) -> list[VersionLabel]:
    if workspace_id is None:
        return []
    rows = (db.query(VersionLabel).filter(VersionLabel.workspace_id == workspace_id)
            .order_by(VersionLabel.position, VersionLabel.key).all())
    if not rows:
        for i, d in enumerate(DEFAULT_LABELS):
            db.add(VersionLabel(workspace_id=workspace_id, position=i, **d))
        db.flush()
        rows = (db.query(VersionLabel).filter(VersionLabel.workspace_id == workspace_id)
                .order_by(VersionLabel.position, VersionLabel.key).all())
    return rows


def label_dict(label: VersionLabel) -> dict:
    return {"key": label.key, "name": label.name, "color": label.color, "protected": label.protected}


def labels_by_revision(db: Session, doc: Document) -> dict:
    """``{revision_id: [label dict, …]}`` for every labelled revision of the document."""
    out: dict = {}
    rows = (db.query(DocumentVersionLabel, VersionLabel)
            .join(VersionLabel, DocumentVersionLabel.label_id == VersionLabel.id)
            .filter(DocumentVersionLabel.document_id == doc.id)
            .order_by(VersionLabel.position).all())
    for dvl, label in rows:
        out.setdefault(dvl.revision_id, []).append(label_dict(label))
    return out


def _label_or_404(db: Session, workspace_id, key: str) -> VersionLabel:
    list_labels(db, workspace_id)  # seed defaults on first use
    label = (db.query(VersionLabel)
             .filter(VersionLabel.workspace_id == workspace_id, VersionLabel.key == key).first())
    if label is None:
        raise HTTPException(status_code=404, detail=f"No version label '{key}' in this workspace")
    return label


def move_label(db: Session, doc: Document, key: str, revision_number: int, user) -> dict:
    """Point ``key`` at the given published revision of ``doc`` (moving it off whichever version had
    it). Protected labels (e.g. production) can only be moved by a human."""
    label = _label_or_404(db, doc_workspace_id(db, doc), key)
    if label.protected and _is_agent(user):
        raise HTTPException(status_code=403,
                            detail=f"'{label.name}' is a protected label — only a human can move it")
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.document_id == doc.id,
                   DocumentRevision.revision_number == revision_number).first())
    if rev is None or (doc.draft_revision_id is not None and rev.id == doc.draft_revision_id):
        raise HTTPException(status_code=404, detail=f"Version {revision_number} of this document not found")
    row = (db.query(DocumentVersionLabel)
           .filter(DocumentVersionLabel.document_id == doc.id, DocumentVersionLabel.label_id == label.id).first())
    previous = None
    if row is None:
        db.add(DocumentVersionLabel(document_id=doc.id, label_id=label.id, revision_id=rev.id, set_by_id=user.id))
    elif row.revision_id != rev.id:
        previous = db.query(DocumentRevision.revision_number).filter(DocumentRevision.id == row.revision_id).scalar()
        row.revision_id, row.set_by_id = rev.id, user.id
    else:
        return {"label": label.key, "revision_number": revision_number, "moved": False}
    activity_log.record_event(
        db, "document_label_moved", repository_id=doc.repository_id,
        actor=user.username, actor_id=user.id,
        old_value=f"v{previous}" if previous is not None else None, new_value=f"v{revision_number}",
        comment=f"{doc.title}: {label.name}",
    )
    db.commit()
    return {"label": label.key, "revision_number": revision_number, "previous_revision_number": previous,
            "moved": True}


def remove_label(db: Session, doc: Document, key: str, user) -> None:
    label = _label_or_404(db, doc_workspace_id(db, doc), key)
    if label.protected and _is_agent(user):
        raise HTTPException(status_code=403,
                            detail=f"'{label.name}' is a protected label — only a human can remove it")
    db.query(DocumentVersionLabel).filter(DocumentVersionLabel.document_id == doc.id,
                                          DocumentVersionLabel.label_id == label.id).delete()
    db.commit()


def revision_at_label(db: Session, doc: Document, key: str) -> DocumentRevision:
    label = _label_or_404(db, doc_workspace_id(db, doc), key)
    row = (db.query(DocumentVersionLabel)
           .filter(DocumentVersionLabel.document_id == doc.id, DocumentVersionLabel.label_id == label.id).first())
    if row is None:
        raise HTTPException(status_code=404, detail=f"No version of this document is labelled '{label.name}'")
    return db.query(DocumentRevision).filter(DocumentRevision.id == row.revision_id).first()


# ── stages ─────────────────────────────────────────────────────────────────────


def list_stages(db: Session, workspace_id) -> list[DocumentStage]:
    if workspace_id is None:
        return []
    rows = (db.query(DocumentStage).filter(DocumentStage.workspace_id == workspace_id)
            .order_by(DocumentStage.position, DocumentStage.key).all())
    if not rows:
        for i, d in enumerate(DEFAULT_STAGES):
            db.add(DocumentStage(workspace_id=workspace_id, position=i, **d))
        db.flush()
        rows = (db.query(DocumentStage).filter(DocumentStage.workspace_id == workspace_id)
                .order_by(DocumentStage.position, DocumentStage.key).all())
    return rows


def stage_dict(stage: DocumentStage) -> dict:
    return {"key": stage.key, "name": stage.name, "color": stage.color, "phase": stage.phase,
            "readiness": PHASE_READINESS.get(stage.phase)}


def _readiness(doc: Document) -> str:
    r = doc.readiness
    return (r.value if hasattr(r, "value") else r) or "draft"


def effective_stage(db: Session, doc: Document, stages: Optional[list] = None) -> Optional[dict]:
    """The document's stage: its chosen stage if that stage belongs to its current readiness phase,
    else the first stage of that phase (so a phase change made by submit/approve/request-changes lands
    on the right stage automatically)."""
    stages = stages if stages is not None else list_stages(db, doc_workspace_id(db, doc))
    phase = READINESS_PHASE.get(_readiness(doc))
    in_phase = [s for s in stages if s.phase == phase]
    if not in_phase:
        return None
    chosen = next((s for s in in_phase if s.key == doc.stage_key), None)
    return stage_dict(chosen or in_phase[0])


# Phase changes a stage move may make, and what each one does (mirrors the spec lifecycle endpoints in
# api/documents.py: submit-for-review / approve / request-changes / resume-editing, plus the
# build/done moves normally driven by claim + close).
_PHASE_STEP = {
    ("draft", "in_review"): "submit",
    ("in_review", "agent_ready"): "approve",
    ("in_review", "needs_rework"): "request_changes",
    ("needs_rework", "draft"): "resume",
    ("agent_ready", "in_progress"): "start",
    ("in_progress", "done"): "finish",
    ("in_progress", "needs_rework"): "rework",
    ("done", "in_progress"): "reopen",
}
# Steps that release or reassign work downstream — a person must do them (accountability rule).
_HUMAN_STEPS = {"approve", "request_changes", "start", "finish", "rework", "reopen"}
_PATH_HINT = {
    "draft": "Draft → In Review (submit)",
    "in_review": "In Review → Approved (approve) or → Needs Rework (request changes)",
    "needs_rework": "Needs Rework → Draft (reopen)",
    "agent_ready": "Approved → In Progress",
    "in_progress": "In Progress → Done, or → Needs Rework",
    "done": "Done → In Progress (reopen)",
}


def _may_review(db: Session, doc: Document, user) -> bool:
    """Approve / request changes: the workspace owner or an admin, the repo owner (repo docs), or a
    reviewer this document is waiting on."""
    from ..models.document import DocumentReview, ReviewStatus
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    ws_id = doc_workspace_id(db, doc)
    ws = db.query(Workspace).filter(Workspace.id == ws_id).first() if ws_id else None
    if ws is not None and (ws.owner_id == user.id or "admin" in (get_user_roles(user.username, ws.slug) or [])):
        return True
    if doc.repository_id:
        from ..models.repository import Repository
        repo = db.query(Repository).filter(Repository.id == doc.repository_id).first()
        if repo is not None and repo.owner_id == user.id:
            return True
    return db.query(DocumentReview).filter(
        DocumentReview.document_id == doc.id, DocumentReview.reviewer_id == user.id,
        DocumentReview.status == ReviewStatus.PENDING).first() is not None


def _ac_bar(db: Session, doc: Document) -> None:
    """A structured spec (one with sections) needs acceptance criteria on every requirement section
    before review/approval — the same bar as the spec endpoints. Plain documents have no sections and
    aren't held to it."""
    from ..api.documents import _sections_missing_ac
    missing = _sections_missing_ac(doc, db)
    if missing:
        raise HTTPException(status_code=422,
                            detail=f"{len(missing)} section(s) missing acceptance criteria: {', '.join(missing[:3])}")


def _change_phase(db: Session, doc: Document, target_readiness: str, user, *,
                  from_name: str = "", to_name: str = "") -> None:
    """Run the lifecycle step from the document's readiness to ``target_readiness`` with its gates."""
    from sqlalchemy import func
    from ..core.actors import require_human
    from ..models.document import DocumentComment, DocumentLockLog, DocumentReview, ReviewStatus
    cur = _readiness(doc)
    step = _PHASE_STEP.get((cur, target_readiness))
    if step is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Can't move straight from {from_name or cur} to {to_name or target_readiness} — "
                                   f"next step from here: {_PATH_HINT.get(cur, 'none')}.")
    if step in _HUMAN_STEPS:
        require_human(user, "This stage change")
    if step in ("approve", "request_changes") and not _may_review(db, doc, user):
        raise HTTPException(status_code=403, detail="Only a workspace owner/admin or an assigned reviewer can do this")
    if step in ("submit", "approve"):
        _ac_bar(db, doc)
    if step == "approve":
        from .comment_threads import open_thread_count
        open_comments = open_thread_count(db, doc)   # open threads on this version, as the panel shows
        if open_comments:
            raise HTTPException(status_code=409,
                                detail=f"{open_comments} open comment thread(s) must be resolved before approval")

    doc.readiness = target_readiness
    if step in ("submit", "resume"):
        doc.review_status = "pending"
    elif step == "approve":
        doc.review_status = "approved"
        doc.is_locked, doc.locked_by_id, doc.locked_at = True, user.id, func.now()
        doc.lock_reason = "Approved agent-ready (spec gate)"
        db.add(DocumentReview(document_id=doc.id, reviewer_id=user.id, requested_by_id=user.id,
                              status=ReviewStatus.APPROVED, body="Approved (moved to an approved stage)"))
        db.add(DocumentLockLog(document_id=doc.id, action="lock", user_id=user.id, reason="spec gate: agent_ready"))
    elif step in ("request_changes", "rework"):
        doc.review_status = "changes_requested"
        doc.is_locked, doc.locked_by_id, doc.locked_at, doc.lock_reason = False, None, None, None
        db.add(DocumentReview(document_id=doc.id, reviewer_id=user.id, requested_by_id=user.id,
                              status=ReviewStatus.CHANGES_REQUESTED, body="Changes requested (moved to a rework stage)"))


def set_stage(db: Session, doc: Document, key: str, user) -> dict:
    """Move the document to a stage. Within its current phase the move is free. Into another phase it
    runs that lifecycle step with the same gates as the spec actions (submit / approve / request
    changes / reopen; start / finish / reopen for built work): approval and other release steps need a
    person with review rights, steps can't be skipped, and structured specs keep their AC bar."""
    stages = list_stages(db, doc_workspace_id(db, doc))
    target = next((s for s in stages if s.key == key), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"No stage '{key}' in this workspace")
    before = effective_stage(db, doc, stages)
    phase = READINESS_PHASE.get(_readiness(doc))
    if target.phase != phase:
        _change_phase(db, doc, PHASE_READINESS[target.phase], user,
                      from_name=(before or {}).get("name", ""), to_name=target.name)
    if doc.stage_key != target.key or target.phase != phase:
        doc.stage_key = target.key
        activity_log.record_event(
            db, "document_stage_changed", repository_id=doc.repository_id,
            actor=user.username, actor_id=user.id,
            old_value=before["name"] if before else None, new_value=target.name, comment=doc.title,
        )
        db.commit()
    return stage_dict(target)


def validate_phase(phase: str) -> str:
    if phase not in PHASES:
        raise HTTPException(status_code=422, detail=f"phase must be one of {', '.join(PHASES)}")
    return phase


def enrich_revisions(db: Session, doc: Document, items: list) -> None:
    """Attach labels + GitHub commit info to revision summary items (in place)."""
    from ..models.document_lifecycle import GitHubDocMirror
    from .github_doc_mirror import commit_url
    by_rev = labels_by_revision(db, doc)
    ws_id = doc_workspace_id(db, doc)
    repo_full = None
    if ws_id is not None:
        repo_full = db.query(GitHubDocMirror.repo_full_name).filter(GitHubDocMirror.workspace_id == ws_id).scalar()
    for item in items:
        item.labels = by_rev.get(item.id, [])
        item.git_commit_url = commit_url(repo_full, item.git_commit_sha)
