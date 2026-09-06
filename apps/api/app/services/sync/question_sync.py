"""Open-question ↔ tracker round-trip (atlas #695 plugin slice, Linear first).

The journey: an open ``SpecQuestion`` on a spec is mirrored INTO a Linear issue (with the
doc context + a deep link back to Atlas); the responsible person answers *in Linear* by
commenting (or closing) the issue; that answer flows back over the sync webhook and is
recorded on the ``SpecQuestion`` — attributed via ``answered_by_external`` (the field built
exactly for out-of-Atlas answers) and mirrored into the unified decisions surface, same as an
in-Atlas answer.

Rides the sync engine's rails: ``IssueSyncLink`` (entity_type='spec_question'), the provider
registry, and per-repo ``ProjectSyncMapping``. No new tables.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...core.config import settings
from ...models.document import Document, SpecQuestion
from ...models.sync_integration import IssueSyncLink, ProjectSyncMapping
from .canonical import CanonicalIssue
from .mapping import field_maps_from
from . import engine, registry
from .provider import WebhookEvent

logger = logging.getLogger(__name__)

_UNSET = object()


# ── target resolution ───────────────────────────────────────────────────────────────────
def target_mapping(db: Session, document: Document, provider_key: str = "linear") -> Optional[ProjectSyncMapping]:
    """Which external team a question is filed into: the doc's repo mapping if it has one,
    else the workspace's first enabled mapping for this provider. None ⇒ not configured."""
    if getattr(document, "repository_id", None):
        m = engine.mapping_for(db, document.repository_id, provider_key)
        if m and m.enabled:
            return m
    if getattr(document, "workspace_id", None):
        return (db.query(ProjectSyncMapping)
                .filter(ProjectSyncMapping.workspace_id == document.workspace_id,
                        ProjectSyncMapping.provider == provider_key,
                        ProjectSyncMapping.enabled.is_(True))
                .order_by(ProjectSyncMapping.created_at.asc()).first())
    return None


def _doc_deep_link(document: Document) -> str:
    base = (settings.FRONTEND_BASE_URL or "").rstrip("/")
    # Workspace docs live at /workspaces/{slug}/docs/{id}; we only have the workspace id here,
    # so link by document id under the app — the app resolves it. Repo docs keep the same id.
    return f"{base}/docs/{document.id}" if base else f"/docs/{document.id}"


def _issue_for_question(q: SpecQuestion, document: Document) -> CanonicalIssue:
    ref = q.ref or "Q"
    title = f"[Atlas {ref}] {(q.question or '').strip()[:90]}"
    lines = [q.question or "", ""]
    if q.options:
        lines.append("Options:")
        lines.extend(f"- {o}" for o in q.options)
        lines.append("")
    lines.append(f"From spec: {document.title or document.id}")
    lines.append(_doc_deep_link(document))
    lines.append("")
    lines.append("↩️ Answer by commenting on this issue (or closing it) — your reply is "
                 "recorded as the decision back in Atlas.")
    return CanonicalIssue(title=title, body="\n".join(lines), status="open", type="task")


# ── outbound: question → tracker issue ───────────────────────────────────────────────────
def push_question(db: Session, question_id, provider_key: str = "linear", *,
                  _provider=None, _conn: Any = _UNSET) -> dict:
    q = db.query(SpecQuestion).filter(SpecQuestion.id == question_id).first()
    if not q:
        return {"status": "skipped", "reason": "question_not_found"}
    if q.status != "open":
        return {"status": "skipped", "reason": "not_open"}
    document = db.query(Document).filter(Document.id == q.document_id).first()
    if not document:
        return {"status": "skipped", "reason": "doc_not_found"}

    mapping = target_mapping(db, document, provider_key)
    if not mapping:
        return {"status": "skipped", "reason": "no_mapping"}

    existing = (db.query(IssueSyncLink)
                .filter(IssueSyncLink.provider == provider_key,
                        IssueSyncLink.entity_type == "spec_question",
                        IssueSyncLink.entity_id == q.id).first())
    if existing:
        return {"status": "exists", "external_id": existing.external_id,
                "external_url": existing.external_url}

    provider = _provider or registry.get_provider(provider_key)
    if not provider:
        return {"status": "skipped", "reason": "no_provider"}
    conn = _conn if _conn is not _UNSET else engine.connection_for(db, mapping.workspace_id, provider_key)

    ref = provider.create_issue(conn, field_maps_from(mapping), mapping.external_project_id,
                                _issue_for_question(q, document))
    link = IssueSyncLink(
        workspace_id=mapping.workspace_id, provider=provider_key, entity_type="spec_question",
        entity_id=q.id, external_id=ref.external_id, external_key=ref.external_key,
        external_url=ref.external_url, origin="atlas", last_direction="outbound",
        last_synced_at=engine._now(),
    )
    db.add(link)
    db.commit()
    return {"status": "created", "external_id": ref.external_id, "external_key": ref.external_key,
            "external_url": ref.external_url}


# ── inbound: an answer from the tracker → the SpecQuestion ────────────────────────────────
def _record_answer(db: Session, q: SpecQuestion, *, answer_text: str,
                   source: str, actor_id: Optional[str], actor_label: Optional[str]) -> None:
    """Mirror the in-Atlas answer path (change_events.update_open_question) but attribute the
    answer to an EXTERNAL actor via answered_by_external, and capture the decision."""
    from sqlalchemy.sql import func
    q.answer = answer_text.strip() or None
    q.status = "answered" if q.answer else "open"
    q.classification = "known" if q.answer else "unknown"
    q.answered_by_external = {"source": source, "id": actor_id, "label": actor_label}
    q.answered_at = func.now() if q.answer else None
    db.flush()
    if q.status == "answered" and q.answer:
        try:
            from .. import decision_capture
            doc = db.query(Document).filter(Document.id == q.document_id).first()
            decision_capture.record_spec_question_decision(db, q, doc)
        except Exception:
            logger.exception("external answer decision mirror failed for question %s", q.id)


def handle_webhook(db: Session, provider_key: str, event: WebhookEvent) -> Optional[dict]:
    """If this inbound event targets a question-linked tracker issue, record the answer and
    return a result; otherwise return None so the caller falls through to the issue engine."""
    # A comment carries the answer text; its PARENT issue is what's linked to the question.
    if event.entity_type == "comment":
        parent = event.external_issue_id
        if not parent:
            return None
        link = _question_link(db, provider_key, parent)
        if not link:
            return None
        q = db.query(SpecQuestion).filter(SpecQuestion.id == link.entity_id).first()
        if not q or q.status != "open":
            return {"status": "ignored", "reason": "question_absent_or_answered"}
        c = event.canonical_comment
        author = c.author if c else None
        _record_answer(db, q, answer_text=(c.body if c else ""), source=provider_key,
                       actor_id=(author.external_id or author.email) if author else None,
                       actor_label=(author.display_name or author.email) if author else None)
        _stamp(link)
        db.commit()
        return {"status": "answered", "question_id": str(q.id)}

    # Closing the linked issue (state → completed/canceled) resolves the question.
    if event.entity_type == "issue":
        link = _question_link(db, provider_key, event.external_id)
        if not link:
            return None
        state_type = ((event.raw.get("data") or {}).get("state") or {}).get("type")
        if state_type not in ("completed", "canceled"):
            return {"status": "ignored", "reason": "not_a_close"}
        q = db.query(SpecQuestion).filter(SpecQuestion.id == link.entity_id).first()
        if not q or q.status != "open":
            return {"status": "ignored", "reason": "question_absent_or_answered"}
        _record_answer(db, q, answer_text="(Resolved in Linear)", source=provider_key,
                       actor_id=None, actor_label=None)
        _stamp(link)
        db.commit()
        return {"status": "resolved", "question_id": str(q.id)}
    return None


def _question_link(db: Session, provider_key: str, external_issue_id: str) -> Optional[IssueSyncLink]:
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == provider_key,
                    IssueSyncLink.entity_type == "spec_question",
                    IssueSyncLink.external_id == external_issue_id).first())


def _stamp(link: IssueSyncLink) -> None:
    link.origin = "external"
    link.last_direction = "inbound"
    link.last_synced_at = engine._now()
