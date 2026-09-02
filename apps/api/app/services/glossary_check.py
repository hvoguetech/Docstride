"""Glossary conflict surfacing (atlas #688) — check a generated/refined document against the authored
glossary and flag issues as open questions on the doc:

  * coined_synonym (deterministic): the doc uses a CONFIRMED synonym (an alias's ``alias_label``) instead
    of the canonical term — e.g. "OMS" where the workspace canon is "Order Management System".
  * contradiction (LLM): an authored term that appears in the doc is used in a way that CONTRADICTS its
    authored definition. Atlas-side (call_llm over ``term_definitions`` + doc snippets); no graph-svc.

Findings are filed as ``SpecQuestion``s (classification ``needs_decision``) so they surface in the
Builder Readiness tab like any other open question. Everything is fail-open — a check never breaks
generation."""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_MAX_TERMS = 30          # cap LLM contradiction checks per doc
_SNIPPET = 300
_BATCH = 12


def _current_text(db: Session, document) -> str:
    from ..models.document import DocumentRevision
    rid = document.draft_revision_id or document.current_revision_id
    if not rid:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == rid).first()
    return (rev.content_text if rev and rev.content_text else "") or ""


def _appears(label: str, low: str) -> bool:
    """Word-ish, case-insensitive presence of ``label`` in the lowercased text."""
    l = (label or "").lower()
    if not l:
        return False
    return re.search(r"(?<![\w])" + re.escape(l) + r"(?![\w])", low) is not None


def _snippet(content: str, label: str) -> str:
    low = content.lower()
    i = low.find(label.lower())
    if i < 0:
        return ""
    start = max(0, i - _SNIPPET // 2)
    end = min(len(content), i + len(label) + _SNIPPET // 2)
    return content[start:end].strip()


def _coined_synonyms(db: Session, workspace_id, content: str) -> list[dict]:
    low = content.lower()
    try:
        rows = db.execute(text(
            "select canonical_label, alias_label from term_aliases where workspace_id = :ws"),
            {"ws": str(workspace_id)}).fetchall()
    except Exception:  # pragma: no cover
        return []
    out = []
    for canon, alias in rows:
        if not canon or not alias or canon.lower() == alias.lower():
            continue
        if _appears(alias, low):
            out.append({"kind": "coined_synonym", "term": alias, "canonical": canon,
                        "detail": f'The document uses "{alias}" — this workspace\'s canonical term is '
                                  f'"{canon}". Use the canonical term (or confirm "{alias}" is intended).'})
    return out


_ADJ_SYSTEM = (
    "You are checking a product document against a workspace's AUTHORED glossary. For each term you get "
    "its authored DEFINITION and an EXCERPT from the document where the term is used. Decide whether the "
    "document CONTRADICTS the authored definition (uses the term to mean something materially different / "
    "incompatible). Ignore mere elaboration, added detail, or the doc not defining it. Return STRICT JSON: "
    '{"items":[{"i":<index>,"contradicts":true|false,"detail":"<one line: how it diverges>"}]}. '
    "PRECISION MATTERS: contradicts=true only for a genuine, material conflict; when in doubt, false."
)


def _contradictions(db: Session, workspace_id, workspace_slug, content: str) -> list[dict]:
    from ..models.term_definition import TermDefinition
    from . import ai_stage_resolver
    from .llm import call_llm

    low = content.lower()
    defs = (db.query(TermDefinition.label, TermDefinition.definition)
            .filter(TermDefinition.workspace_id == workspace_id).all())
    present = [(lbl, d) for lbl, d in defs if d and _appears(lbl, low)][:_MAX_TERMS]
    if not present:
        return []
    creds = ai_stage_resolver.effective_creds(db, workspace_id, "spec_writer")
    if not creds or not getattr(creds, "api_key", None):
        return []   # can't LLM-check without creds — coined-synonym still ran

    items = [{"label": lbl, "definition": (d or "")[:400], "excerpt": _snippet(content, lbl)}
             for lbl, d in present]
    out: list[dict] = []
    for off in range(0, len(items), _BATCH):
        batch = items[off:off + _BATCH]
        payload = [{"i": i, "term": it["label"], "definition": it["definition"], "excerpt": it["excerpt"]}
                   for i, it in enumerate(batch)]
        try:
            raw = call_llm(_ADJ_SYSTEM, json.dumps(payload), model=creds.model, api_key=creds.api_key,
                           stage="spec_writer", workspace_slug=workspace_slug)
            data = json.loads(_strip_fence(raw or "{}"))
            for x in data.get("items", []):
                if x.get("contradicts") and isinstance(x.get("i"), int) and 0 <= x["i"] < len(batch):
                    it = batch[x["i"]]
                    out.append({"kind": "contradiction", "term": it["label"],
                                "detail": f'"{it["label"]}" may be used in a way that contradicts its '
                                          f'glossary definition: {str(x.get("detail") or "").strip()[:200]}'})
        except Exception:  # pragma: no cover - a bad LLM batch is skipped, never fatal
            logger.debug("glossary contradiction batch failed", exc_info=True)
    return out


def _strip_fence(t: str) -> str:
    t = (t or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def check_document(db: Session, document, workspace_id, *, workspace_slug: Optional[str] = None,
                   content: Optional[str] = None) -> list[dict]:
    """All glossary findings for a document — coined synonyms (deterministic) + contradictions (LLM)."""
    if not workspace_id:
        return []
    try:
        text_ = content if content is not None else _current_text(db, document)
        if not text_.strip():
            return []
        return _coined_synonyms(db, workspace_id, text_) + \
            _contradictions(db, workspace_id, workspace_slug, text_)
    except Exception:  # pragma: no cover - checking must never break the caller
        logger.debug("glossary check failed", exc_info=True)
        return []


def maybe_autocheck(db: Session, document, workspace_id, repository=None, content: Optional[str] = None,
                    workspace_slug: Optional[str] = None) -> int:
    """Run the glossary check + file findings IFF the workspace policy has glossary_autocheck on and
    grounding isn't off. Returns the number of new open questions filed. Fail-open."""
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
        if not policy.get("glossary_autocheck", True) or policy.get("glossary_grounding") == "off":
            return 0
        findings = check_document(db, document, workspace_id, workspace_slug=workspace_slug, content=content)
        return file_findings(db, document, findings)
    except Exception:  # pragma: no cover
        logger.debug("maybe_autocheck failed", exc_info=True)
        return 0


def file_findings(db: Session, document, findings: list[dict], *, actor_id=None) -> int:
    """File each finding as a needs_decision SpecQuestion on the doc (deduped by question text). Returns
    the number of NEW questions created."""
    from ..models.document import SpecQuestion, next_question_ref
    if not findings:
        return 0
    existing = {q.question for q in db.query(SpecQuestion.question)
                .filter(SpecQuestion.document_id == document.id).all()}
    made = 0
    for f in findings:
        q = f"[Glossary] {f.get('detail') or f.get('term')}"
        if q in existing:
            continue
        db.add(SpecQuestion(document_id=document.id, ref=next_question_ref(db, document.id),
                            question=q, classification="needs_decision", source="manual", status="open"))
        existing.add(q)
        made += 1
    if made:
        db.commit()
    return made
