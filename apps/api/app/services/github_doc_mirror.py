"""One-way GitHub mirror for documents (models/document_lifecycle.GitHubDocMirror).

Whenever a document's LIVE version changes (create, publish, live save, revert, agent edit), the
change is noticed by an ORM hook on ``Document.current_revision_id`` and — after the transaction
commits — a background task commits that version's markdown to the workspace's configured
repo/branch/base_path and records the commit SHA on the revision. GitHub is a read-only mirror:
edits made there do not flow back.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timezone

from sqlalchemy import event
from sqlalchemy.orm import Session, object_session

from ..models.document import Document, DocumentRevision

logger = logging.getLogger(__name__)
_PENDING = "github_mirror_pending"


# ── hook: notice live-version changes, enqueue after commit ───────────────────


@event.listens_for(Document.current_revision_id, "set")
def _on_live_revision(target, value, oldvalue, initiator):
    if value is None or value == oldvalue:
        return
    sess = object_session(target)
    if sess is not None:
        sess.info.setdefault(_PENDING, set()).add(str(value))


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    pending = session.info.pop(_PENDING, None)
    if pending:
        for rev_id in pending:
            _enqueue(rev_id)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop(_PENDING, None)


def _enqueue(revision_id: str) -> None:
    def _send():
        try:
            from ..tasks.github_doc_mirror_tasks import mirror_document_revision
            mirror_document_revision.delay(revision_id)
        except Exception:
            logger.debug("could not enqueue github mirror for revision %s", revision_id, exc_info=True)
    # Off the request path: publishing to an unreachable broker can block for seconds.
    threading.Thread(target=_send, daemon=True).start()


# ── the mirror itself ─────────────────────────────────────────────────────────


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "document").lower()).strip("-")
    return (s or "document")[:80]


def _front_matter(doc: Document, rev: DocumentRevision, labels: list) -> str:
    def q(v) -> str:
        return '"' + str(v).replace('"', '\\"') + '"'
    lines = ["---", f"atlas_document_id: {doc.id}", f"title: {q(doc.title)}",
             f"version: {rev.revision_number}"]
    if labels:
        lines.append(f"labels: [{', '.join(labels)}]")
    if rev.summary:
        lines.append(f"summary: {q(rev.summary)}")
    lines.append(f"updated_at: {(rev.created_at or datetime.now(timezone.utc)).isoformat()}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def mirror_revision(db: Session, revision_id: str) -> dict:
    """Commit one revision to the workspace's mirror repo; record the SHA (or the error) on it."""
    from ..models.document_lifecycle import GitHubDocMirror
    from . import document_lifecycle, github_install
    from .connectors import github_api

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == revision_id).first()
    if rev is None:
        return {"skipped": "revision not found"}
    doc = db.query(Document).filter(Document.id == rev.document_id).first()
    if doc is None or doc.current_revision_id != rev.id:
        return {"skipped": "not the live version"}
    ws_id = document_lifecycle.doc_workspace_id(db, doc)
    cfg = db.query(GitHubDocMirror).filter(GitHubDocMirror.workspace_id == ws_id).first() if ws_id else None
    if cfg is None or not cfg.enabled:
        return {"skipped": "mirror not configured"}
    token = github_install.installation_token(db, ws_id)
    if not token:
        rev.git_sync_error = "GitHub App not installed for this workspace"
        db.commit()
        return {"error": rev.git_sync_error}

    owner, _, repo = cfg.repo_full_name.partition("/")
    # Keep a document at one path across title changes: reuse its last mirrored path.
    prev_path = (db.query(DocumentRevision.git_path)
                 .filter(DocumentRevision.document_id == doc.id, DocumentRevision.git_path.isnot(None))
                 .order_by(DocumentRevision.revision_number.desc()).limit(1).scalar())
    path = prev_path or f"{cfg.base_path.strip('/')}/{_slug(doc.title)}-{str(doc.id)[:8]}.md"
    labels = [l["key"] for l in document_lifecycle.labels_by_revision(db, doc).get(rev.id, [])]
    content = _front_matter(doc, rev, labels) + (rev.content_text or "")
    message = f"docs: {doc.title} v{rev.revision_number}" + (f" — {rev.summary}" if rev.summary else "")
    try:
        sha = github_api.get_file_sha(token, owner, repo, path, ref=cfg.branch)
        result = github_api.put_file(token, owner, repo, path, content=content, message=message[:200],
                                     branch=cfg.branch, sha=sha)
        rev.git_commit_sha = (result.get("commit") or {}).get("sha")
        rev.git_path = path
        rev.git_synced_at = datetime.now(timezone.utc)
        rev.git_sync_error = None
        db.commit()
        return {"commit": rev.git_commit_sha, "path": path}
    except Exception as exc:  # noqa: BLE001 — surface any failure on the revision
        detail = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        rev.git_sync_error = detail[:1000]
        db.commit()
        logger.warning("github mirror failed for revision %s: %s", revision_id, rev.git_sync_error)
        return {"error": rev.git_sync_error}


def commit_url(repo_full_name: str | None, sha: str | None) -> str | None:
    return f"https://github.com/{repo_full_name}/commit/{sha}" if repo_full_name and sha else None
