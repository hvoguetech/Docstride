"""Signal intake (SpecOps, atlas #610).

Classify an incoming product signal (a Slack message, a Linear/Jira change, an external
announcement) to the ONE active spec it most likely affects, so it can become a ChangeEvent on that
spec automatically. This is the "signal → relevant spec identified" step of the change-intelligence
loop; connector/webhook wiring calls the ingest endpoint that uses this.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import ContextStatus, Document
from . import llm
from .impact_analysis import _extract_json

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You match an incoming product signal to the ONE existing spec it most likely affects. If nothing "
    "clearly matches, return an empty document_id. Reply with STRICT JSON and nothing else."
)


def classify_signal(db: Session, workspace, material: str, source: Optional[str] = None) -> Optional[str]:
    """Return the workspace spec id a signal most likely affects, or None."""
    docs = (db.query(Document)
            .filter(Document.workspace_id == workspace.id,
                    Document.repository_id.is_(None),
                    Document.context_status == ContextStatus.active)
            .order_by(Document.updated_at.desc()).limit(60).all())
    if not docs:
        return None

    catalog = "\n".join(f"- [{d.id}] {d.title}" for d in docs)
    user = (
        f"# Existing specs\n{catalog}\n\n"
        f"# Incoming signal\nSource: {source or ''}\n{(material or '')[:3000]}\n\n"
        'Return JSON: {"document_id":"<the id in brackets of the best-matching spec, or empty if none '
        'clearly matches>","confidence":"high|medium|low"}.'
    )
    raw = llm.call_llm(_SYSTEM, user, stage="spec_writer", workspace_slug=getattr(workspace, "slug", None))
    if not raw:
        return None
    try:
        p = json.loads(_extract_json(raw))
        did = str(p.get("document_id") or "").strip() if isinstance(p, dict) else ""
        if did and any(str(d.id) == did for d in docs):
            return did
    except Exception as e:
        logger.error("signal_intake.classify_signal: unparseable result: %s", e)
    return None
