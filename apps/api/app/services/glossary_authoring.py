"""Glossary authoring loop (atlas #689) — close the loop: when a document introduces domain terms that
aren't in the glossary yet, PROPOSE definitions for them (as ``suggested`` term_definitions a human then
verifies). Reuses the proven term+definition extractor (business_profile.extract_glossary_terms) over the
doc's text. Novel-only: never clobbers an existing (esp. verified) definition, and skips blocklisted terms.
Fail-open; on-demand or (opt-in) automatic after generation."""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_MAX_NEW = 25


def _current_text(db: Session, document) -> str:
    from ..models.document import DocumentRevision
    rid = document.draft_revision_id or document.current_revision_id
    if not rid:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == rid).first()
    return (rev.content_text if rev and rev.content_text else "") or ""


def propose_terms(db: Session, document, workspace_id, *, actor_id=None,
                  content: Optional[str] = None) -> list[dict]:
    """Extract candidate glossary terms from the doc and create ``suggested`` definitions for the NOVEL
    ones (not already defined, not blocklisted). Returns the newly-proposed [{term, term_id, definition}]."""
    if not workspace_id:
        return []
    try:
        from . import business_profile as bp, semantica_ingest
        from ..models.term_definition import TermDefinition

        text_ = content if content is not None else _current_text(db, document)
        if not text_.strip():
            return []
        try:
            terms = bp.extract_glossary_terms(db, workspace_id, text_)
        except bp.BusinessProfileError:
            return []   # no LLM configured → nothing to propose
        if not terms:
            return []

        blocked = set(semantica_ingest.workspace_blocklist(db, str(workspace_id)) or [])
        existing = {t for (t,) in db.query(TermDefinition.term_id)
                    .filter(TermDefinition.workspace_id == workspace_id).all()}
        made: list[dict] = []
        for t in terms:
            label = (t.get("term") or "").strip()
            definition = (t.get("definition") or "").strip()
            if not label or not definition:
                continue
            tid = semantica_ingest.term_id_for(str(workspace_id), label)
            if tid in existing or tid in blocked:
                continue
            db.add(TermDefinition(workspace_id=workspace_id, term_id=tid, label=label[:200],
                                  definition=definition, status="suggested", authored_by=actor_id))
            existing.add(tid)
            made.append({"term": label, "term_id": tid, "definition": definition})
            if len(made) >= _MAX_NEW:
                break
        if made:
            db.commit()
        return made
    except Exception:  # pragma: no cover - authoring loop is best-effort
        logger.debug("glossary propose_terms failed", exc_info=True)
        return []


def maybe_autopropose(db: Session, document, workspace_id, repository=None,
                      content: Optional[str] = None) -> int:
    """Propose terms IFF the workspace policy has glossary_autopropose on (default OFF). Returns count."""
    try:
        from ..models.graph_quality_config import resolve_graph_quality_policy
        from ..models.workspace import Workspace
        if not workspace_id:
            return 0
        if repository is not None:
            policy = resolve_graph_quality_policy(db, repository=repository)
        else:
            ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
            policy = resolve_graph_quality_policy(db, workspace=ws)
        if not policy.get("glossary_autopropose", False):
            return 0
        return len(propose_terms(db, document, workspace_id, content=content))
    except Exception:  # pragma: no cover
        logger.debug("maybe_autopropose failed", exc_info=True)
        return 0
