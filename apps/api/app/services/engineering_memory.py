"""Engineering Memory — distil a finished run into a structured, governed knowledge record.

Where reflection memory (``reflect_engine`` + ``RunLesson``) captures atomic "when using X, do Y"
lessons, Engineering Memory captures the STRUCTURED record of a completed task —
    Task · Root Cause · Files Changed · Decision · Tradeoffs · Regression Tests · Related Components
— as a governed :class:`Document` with ``context_type=decision`` (append-only, superseded not
edited). The record is the browsable, human-verifiable, supersedable KB artifact; it is
auto-chunked + embedded so ``context_assembly`` ranks it into future runs' context. The atomic
``units`` distilled alongside it are written as typed :class:`RunLesson` rows (already embedded +
injected into ``get_agent_context``) linked back to the record.

This module owns only PERSISTENCE + normalization; the LLM extraction (prompt + parse) lives in
``reflect_engine`` and hands us the parsed dict. Everything here is best-effort and flushes
without committing — the reflect run's worker owns the transaction, exactly like the lesson path.

Accountability (per platform policy): the record is agent-DRAFTED — ``authored_by_type='agent'``,
``verified_by_human=False`` — and units start ``proposed``. A HUMAN verifies the record (top
retrieval tier) / promotes units / supersedes stale knowledge; none of that is a gate on drafting.
"""

from __future__ import annotations

import html as _html
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models.run_lesson import RunLesson, LESSON_SCOPES, LESSON_UNIT_TYPES

logger = logging.getLogger(__name__)

_TITLE_MAX = 80
_CATEGORY_SLUG = "engineering-memory"
_CATEGORY_NAME = "Engineering Memory"
_WS = re.compile(r"\s+")

# unit_type values that are NOT the plain "lesson" default — kept in sync with LESSON_UNIT_TYPES.
_RICH_UNIT_TYPES = tuple(t for t in LESSON_UNIT_TYPES if t != "lesson")


# ── normalized extraction shapes ─────────────────────────────────────────────────


@dataclass
class MemoryUnit:
    unit_type: str = "lesson"
    statement: str = ""
    trigger: Optional[str] = None
    scope_kind: str = "repo"
    scope_value: Optional[str] = None
    components: List[str] = field(default_factory=list)
    confidence: Optional[float] = None


@dataclass
class EngineeringMemoryRecord:
    task: str = ""
    outcome: Optional[str] = None
    root_cause: Optional[str] = None
    decision: Optional[str] = None
    tradeoffs: Optional[str] = None
    files_changed: List[str] = field(default_factory=list)
    regression_tests: List[str] = field(default_factory=list)
    related_components: List[str] = field(default_factory=list)
    units: List[MemoryUnit] = field(default_factory=list)


def _clean(v) -> Optional[str]:
    if v is None:
        return None
    s = _WS.sub(" ", str(v)).strip()
    return s or None


def _str_list(v) -> List[str]:
    if not isinstance(v, (list, tuple)):
        return []
    out: List[str] = []
    for item in v:
        s = _clean(item)
        if s and s not in out:
            out.append(s)
    return out


def normalize_unit(raw) -> Optional[MemoryUnit]:
    """Coerce one model-emitted unit dict into a MemoryUnit, or None if it has no statement."""
    if not isinstance(raw, dict):
        return None
    statement = _clean(raw.get("statement") or raw.get("lesson"))
    if not statement:
        return None
    unit_type = (raw.get("unit_type") or "lesson").strip()
    if unit_type not in LESSON_UNIT_TYPES:
        unit_type = "lesson"
    scope_kind = (raw.get("scope_kind") or "repo").strip()
    if scope_kind not in LESSON_SCOPES:
        scope_kind = "repo"
    conf = raw.get("confidence")
    try:
        conf = float(conf) if conf is not None else None
    except (TypeError, ValueError):
        conf = None
    return MemoryUnit(
        unit_type=unit_type,
        statement=statement,
        trigger=_clean(raw.get("trigger")),
        scope_kind=scope_kind,
        scope_value=_clean(raw.get("scope_value")),
        components=_str_list(raw.get("components")),
        confidence=conf,
    )


def normalize_record(raw) -> Optional[EngineeringMemoryRecord]:
    """Coerce the model's JSON object into an EngineeringMemoryRecord.

    Returns None when there is nothing worth recording (no task and no units) so the caller
    skips the write entirely — an empty record is never persisted."""
    if not isinstance(raw, dict):
        return None
    units = [u for u in (normalize_unit(x) for x in (raw.get("units") or [])) if u]
    task = _clean(raw.get("task"))
    outcome = _clean(raw.get("outcome"))
    if outcome and outcome.lower() not in ("success", "partial", "failed"):
        outcome = None
    if not task and not units:
        return None
    return EngineeringMemoryRecord(
        task=task or "",
        outcome=outcome,
        root_cause=_clean(raw.get("root_cause")),
        decision=_clean(raw.get("decision")),
        tradeoffs=_clean(raw.get("tradeoffs")),
        files_changed=_str_list(raw.get("files_changed")),
        regression_tests=_str_list(raw.get("regression_tests")),
        related_components=_str_list(raw.get("related_components")),
        units=units,
    )


# ── record rendering (markdown / html / tiptap-json in one pass) ──────────────────


def _title(record: EngineeringMemoryRecord, *, issue_ref: Optional[str]) -> str:
    """Deterministic, stable title — so re-extraction of the same task supersedes rather than
    duplicating. Keyed on the issue ref when present (stable across attempts), else the task."""
    core = (record.task or (record.units[0].statement if record.units else "")).strip()
    core = _WS.sub(" ", core)
    if len(core) > _TITLE_MAX:
        core = core[: _TITLE_MAX - 1].rstrip() + "…"
    prefix = f"Engineering Memory — {issue_ref}" if issue_ref else "Engineering Memory"
    return f"{prefix}: {core}" if core else prefix


def _render(record: EngineeringMemoryRecord) -> tuple[str, str, dict]:
    """Render the 7-section record to (content_text markdown, content_html, content_json tiptap).

    All three are produced together from one ordered section list so they never drift; the
    markdown text is what the chunker splits on, so its headings drive retrieval breadcrumbs."""
    # (heading, prose-or-None, bullet-list-or-None)
    sections: list[tuple[str, Optional[str], Optional[List[str]]]] = [
        ("Task", record.task or None, None),
        ("Root Cause", record.root_cause, None),
        ("Decision", record.decision, None),
        ("Tradeoffs", record.tradeoffs, None),
        ("Files Changed", None, record.files_changed),
        ("Regression Tests", None, record.regression_tests),
        ("Related Components", None, record.related_components),
    ]
    if record.units:
        bullets = [
            f"[{u.unit_type}] {u.statement}" + (f" — {u.trigger}" if u.trigger else "")
            for u in record.units
        ]
        sections.append(("Knowledge Units", None, bullets))

    md_parts: list[str] = []
    html_parts: list[str] = []
    json_content: list[dict] = []
    if record.outcome:
        json_content.append({"type": "paragraph", "content": [
            {"type": "text", "text": f"Outcome: {record.outcome}"}]})
        md_parts.append(f"_Outcome: {record.outcome}_")
        html_parts.append(f"<p><em>Outcome: {_html.escape(record.outcome)}</em></p>")

    for heading, prose, bullets in sections:
        json_content.append({"type": "heading", "attrs": {"level": 2},
                             "content": [{"type": "text", "text": heading}]})
        md_parts.append(f"## {heading}")
        html_parts.append(f"<h2>{_html.escape(heading)}</h2>")
        if prose:
            json_content.append({"type": "paragraph", "content": [{"type": "text", "text": prose}]})
            md_parts.append(prose)
            html_parts.append(f"<p>{_html.escape(prose)}</p>")
        elif bullets:
            json_content.append({"type": "bulletList", "content": [
                {"type": "listItem", "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": b}]}]}
                for b in bullets]})
            md_parts.append("\n".join(f"- {b}" for b in bullets))
            html_parts.append("<ul>" + "".join(f"<li>{_html.escape(b)}</li>" for b in bullets) + "</ul>")
        else:
            json_content.append({"type": "paragraph", "content": [{"type": "text", "text": "—"}]})
            md_parts.append("—")
            html_parts.append("<p>—</p>")

    content_text = "\n\n".join(md_parts)
    content_html = "".join(html_parts)
    content_json = {"type": "doc", "content": json_content}
    return content_text, content_html, content_json


# ── author + category resolution ──────────────────────────────────────────────────


def _resolve_author(db: Session, source_run, repository):
    """The user the agent-authored record is attributed to: the run's agent user, else the
    repository owner. None when neither exists — the caller then skips the record (fail-open),
    since Document.author_id is NOT NULL. authored_by_type is always 'agent' regardless."""
    from ..models.user import User

    for uid in (getattr(source_run, "agent_user_id", None), getattr(repository, "owner_id", None)):
        if uid is not None:
            u = db.query(User).filter(User.id == uid).first()
            if u is not None:
                return u
    return None


def _get_or_create_category(db: Session, workspace_id, author):
    """Per-workspace 'Engineering Memory' category (context_type=decision), created lazily on the
    first record. None when the record has no workspace (category_id is nullable on Document)."""
    if workspace_id is None:
        return None
    from ..models.document_category import DocumentCategory
    from ..models.document import ContextType

    cat = (
        db.query(DocumentCategory)
        .filter(DocumentCategory.workspace_id == workspace_id,
                DocumentCategory.slug == _CATEGORY_SLUG)
        .first()
    )
    if cat is not None:
        return cat
    cat = DocumentCategory(
        workspace_id=workspace_id, slug=_CATEGORY_SLUG, name=_CATEGORY_NAME,
        description="Auto-distilled records of completed agent tasks (atlas #519).",
        default_context_type=ContextType.decision,
        created_by_id=getattr(author, "id", None),
    )
    db.add(cat)
    db.flush()
    return cat


# ── persistence ───────────────────────────────────────────────────────────────────


def write_record(db: Session, source_run, repository, record: EngineeringMemoryRecord, *,
                 issue_ref: Optional[str] = None):
    """Persist the record as a governed Document(context_type=decision). Append-only: if an active
    EM record with the same (stable) title already exists in this workspace, the new one SUPERSEDES
    it (old → superseded) rather than editing in place. Flushes; the caller owns the commit.

    Returns the new Document, or None when it can't be attributed to an author (fail-open)."""
    from ..models.document import (
        Document, DocumentRevision, ContextType, ContextStatus,
    )
    from . import chunking

    author = _resolve_author(db, source_run, repository)
    if author is None:
        logger.debug("engineering_memory: no attributable author for run %s; skipping record",
                     getattr(source_run, "id", None))
        return None

    # P2 (atlas #521): derive the AUTHORITATIVE files/tests/components from the source run's trace
    # and let them override the model's guesses in the rendered body (persisted once the doc exists).
    from . import run_files
    changes = []
    try:
        changes = run_files.derive_file_changes(db, source_run)
    except Exception:  # pragma: no cover - derivation is best-effort
        changes = []
    if changes:
        record.files_changed = [c["file_path"] for c in changes if not c["is_test"]]
        record.regression_tests = [c["file_path"] for c in changes if c["is_test"]]
        record.related_components = sorted({c["component_key"] for c in changes})

    workspace_id = getattr(source_run, "workspace_id", None) or getattr(repository, "workspace_id", None)
    title = _title(record, issue_ref=issue_ref)
    content_text, content_html, content_json = _render(record)
    category = _get_or_create_category(db, workspace_id, author)

    derived_from = [{"type": "run", "id": str(source_run.id), "note": "reflect source run"}]
    if getattr(source_run, "issue_id", None):
        derived_from.append({"type": "issue", "id": str(source_run.issue_id)})

    # Append-only supersede: find the active EM record this one replaces (same stable title).
    prior = (
        db.query(Document)
        .filter(
            Document.workspace_id == workspace_id,
            Document.title == title,
            Document.context_type == ContextType.decision,
            Document.context_status == ContextStatus.active,
        )
        .order_by(Document.created_at.desc())
        .first()
    ) if workspace_id is not None else None

    document = Document(
        repository_id=getattr(source_run, "repository_id", None),
        workspace_id=workspace_id,
        title=title,
        author_id=author.id,
        context_type=ContextType.decision,
        context_status=ContextStatus.active,
        authored_by_type="agent",
        source_session_id=getattr(source_run, "session_id", None),
        derived_from=derived_from,
        confidence=_avg_confidence(record),
        category_id=(category.id if category is not None else None),
        supersedes_id=(prior.id if prior is not None else None),
    )
    db.add(document)
    db.flush()

    if prior is not None:
        prior.context_status = ContextStatus.superseded

    rev = DocumentRevision(
        document_id=document.id, revision_number=1, editor_id=author.id, title=title,
        content_json=content_json, content_html=content_html, content_text=content_text,
        summary="Distilled from a completed agent run (engineering memory)",
    )
    db.add(rev)
    db.flush()
    document.current_revision_id = rev.id

    if changes:  # P2: link file → component → record → run for the component aggregation
        try:
            run_files.persist_file_changes(db, source_run, changes, record_document_id=document.id)
        except Exception:  # pragma: no cover - file linkage is best-effort
            logger.debug("engineering_memory: persist_file_changes skipped for doc %s",
                         document.id, exc_info=True)

    try:  # FGA placement — no-op while off (mirrors direction_reuse.promote_direction).
        from ..rbac import fga
        fga.set_document_placement(document.id, author.username, repo_id=getattr(repository, "id", None))
    except Exception:
        pass

    try:
        # Create chunks now (cheap, no network); EMBEDDING is deferred to the async refine job
        # (atlas #527) so the write txn never blocks on an embed call.
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover - chunking is best-effort, never fails the write
        logger.debug("engineering_memory: chunking skipped for doc %s", document.id, exc_info=True)

    return document


def write_units(db: Session, source_run, record: EngineeringMemoryRecord, *,
                document=None, stack: Optional[str] = None) -> int:
    """Write the record's atomic units as typed RunLesson rows (status=proposed), linked to the
    parent record document. Returns the count written. Flushes only.

    Units are NOT embedded here: like every proposed lesson, a unit is embedded + reaches future
    runs only once a HUMAN promotes it (the reflection promote path owns that) — draft ≠ recall."""
    written = 0
    for u in record.units:
        scope_value = u.scope_value or (stack if u.scope_kind == "stack" else None)
        lesson = RunLesson(
            repository_id=getattr(source_run, "repository_id", None),
            workspace_id=getattr(source_run, "workspace_id", None),
            source_run_id=source_run.id,
            issue_id=getattr(source_run, "issue_id", None),
            lesson=u.statement,
            trigger=u.trigger,
            scope_kind=u.scope_kind,
            scope_value=scope_value,
            status="proposed",
            unit_type=u.unit_type,
            record_document_id=(document.id if document is not None else None),
            evidence={
                "source_run_id": str(source_run.id),
                "outcome": (getattr(source_run, "outcome", None) or "")[:500],
                "components": u.components,
            },
        )
        db.add(lesson)
        db.flush()
        written += 1
    return written


def _avg_confidence(record: EngineeringMemoryRecord) -> Optional[float]:
    vals = [u.confidence for u in record.units if isinstance(u.confidence, (int, float))]
    return round(sum(vals) / len(vals), 3) if vals else None


# ── async refine pipeline (atlas #527): embed · verify · dedup, off the write path ─────
#
# The reflect run writes the record + units as `proposed` and returns fast. execute_agent_run then
# enqueues refine_record as a separate Celery job so the expensive/fallible stages are retriable
# and isolated — a failed verify never loses the extracted record. Each stage commits on its own.

_VERIFY_SYSTEM = (
    "You fact-check a distilled engineering-memory record against the ACTUAL code changes + outcome "
    "it was derived from. For each claim decide if the evidence SUPPORTS it. Be strict: mark a claim "
    "'unsupported' when the diff doesn't back it. Output STRICT JSON only."
)
# Cosine distance below which a proposed unit is treated as a duplicate of an existing PROMOTED
# unit (0 = identical). Kept tight so only near-identical knowledge is auto-dismissed.
_UNIT_DEDUP_MAX_DISTANCE = 0.12


def _parse_json(raw: str):
    import json
    import re as _re
    if not raw:
        return None
    m = _re.search(r"```(?:json)?\s*\n(.*?)\n```", raw, _re.DOTALL)
    cand = (m.group(1) if m else raw).strip()
    if not cand.startswith("{") and not cand.startswith("["):
        s, e = cand.find("{"), cand.rfind("}")
        if s == -1 or e <= s:
            return None
        cand = cand[s:e + 1]
    try:
        return json.loads(cand)
    except Exception:
        return None


def refine_record(db: Session, document_id) -> dict:
    """Async follow-up for a freshly-written record: embed it for retrieval, verify its claims
    against the diff, and dedup its units. Each stage is isolated (its own commit; a failure rolls
    back only that stage) so the whole job is safely retriable. Never raises."""
    from ..models.document import Document, ContextType

    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None or doc.context_type != ContextType.decision or doc.authored_by_type != "agent":
        return {"skipped": "not an engineering-memory record"}

    results = {}
    for name, fn in (("embed", _embed_record), ("verify", _verify_record), ("dedup_units", _dedup_units)):
        try:
            results[name] = fn(db, doc)
        except Exception:  # pragma: no cover - each stage is best-effort + independently retriable
            db.rollback()
            logger.debug("engineering_memory.refine: stage %s failed for %s", name, document_id,
                         exc_info=True)
            results[name] = "error"
    return results


def _embed_record(db: Session, document) -> dict:
    """Stage 3a: embed the record's chunks for semantic retrieval (was inline in write; moved off
    the write txn). Fail-open — NULL vectors without an embed key."""
    from . import chunking
    n = chunking.embed_document_chunks(db, document)
    db.commit()
    return {"embedded_chunks": n}


def _source_run_for(db: Session, document):
    """The AgentRun a record was derived from (via derived_from provenance), or None."""
    from ..models.agent_trace import AgentRun
    for d in (document.derived_from or []):
        if isinstance(d, dict) and d.get("type") == "run" and d.get("id"):
            return db.query(AgentRun).filter(AgentRun.id == d["id"]).first()
    return None


def _verify_record(db: Session, document) -> dict:
    """Stage 2: fact-check the record's claims against the real diff + outcome. Sets
    document.confidence and records which fields the evidence doesn't support (into derived_from,
    for the human reviewer + downstream recall ranking). NEVER sets verified_by_human — human
    attestation stays the top-tier gate. Fail-open: no creds / no evidence → no-op."""
    from ..models.repository import Repository
    from . import ai_stage_resolver, run_files
    from .llm import stream_llm

    run = _source_run_for(db, document)
    if run is None:
        return {"skipped": "no source run"}
    repository = (db.query(Repository).filter(Repository.id == document.repository_id).first()
                  if document.repository_id else None)
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "reflect")
    if not getattr(creds, "api_key", None):
        return {"skipped": "no creds"}

    change_digest = run_files.build_change_digest(db, run)
    if not change_digest:
        return {"skipped": "no diff evidence"}

    rev = document.revisions[0] if document.revisions else None
    claims = (rev.content_text if rev else "")[:4000]
    user = (
        f"Record under review:\n\"\"\"\n{claims}\n\"\"\"\n\n"
        f"Evidence — the actual code changes:\n\"\"\"\n{change_digest}\n\"\"\"\n"
        f"Run outcome: {(run.outcome or '')[:400]}\n\n"
        'Return JSON: {"confidence": 0.0-1.0, "fields": {"root_cause": "supported|unsupported|unclear",'
        ' "decision": "...", "tradeoffs": "..."}, "notes": str}. confidence = your overall belief the '
        "record is faithful to the evidence."
    )
    raw = stream_llm(_VERIFY_SYSTEM, user, model=run.model or creds.model,
                     api_key=creds.api_key, on_delta=lambda *a: None)
    parsed = _parse_json(raw or "")
    if not isinstance(parsed, dict):
        return {"skipped": "unparseable verdict"}

    conf = parsed.get("confidence")
    try:
        conf = max(0.0, min(1.0, float(conf))) if conf is not None else None
    except (TypeError, ValueError):
        conf = None
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    unsupported = sorted(k for k, v in fields.items() if str(v).lower() == "unsupported")

    if conf is not None:
        document.confidence = conf
    # Append the verify verdict to provenance (reassign so the JSON column is marked dirty).
    document.derived_from = list(document.derived_from or []) + [{
        "type": "verify", "confidence": conf, "unsupported": unsupported,
        "notes": (parsed.get("notes") or "")[:500],
    }]
    db.commit()
    return {"confidence": conf, "unsupported": unsupported}


def _dedup_units(db: Session, document) -> dict:
    """Stage 3b: embed this record's proposed units and auto-dismiss any that are near-duplicates of
    an already-PROMOTED unit in the same repo — so the human reviewer isn't asked to re-promote
    knowledge we already have. Reuses RunLesson embeddings. Fail-open (no embed key → no dedup)."""
    from . import lesson_memory

    units = (db.query(RunLesson)
             .filter(RunLesson.record_document_id == document.id, RunLesson.status == "proposed")
             .all())
    dismissed = 0
    for u in units:
        lesson_memory.embed_lesson(db, u)  # sets u.embedding (NULL without a key)
        if u.embedding is None or u.repository_id is None:
            continue
        dist = RunLesson.embedding.cosine_distance(u.embedding).label("d")
        nearest = (db.query(RunLesson, dist)
                   .filter(RunLesson.repository_id == u.repository_id,
                           RunLesson.status == "promoted",
                           RunLesson.embedding.isnot(None),
                           RunLesson.id != u.id)
                   .order_by(dist).first())
        if nearest is not None and nearest[1] is not None and nearest[1] < _UNIT_DEDUP_MAX_DISTANCE:
            u.status = "dismissed"
            u.evidence = {**(u.evidence or {}), "dismissed_reason": "duplicate_of_promoted",
                          "duplicate_of": str(nearest[0].id)}
            dismissed += 1
    db.commit()
    return {"units_seen": len(units), "dismissed": dismissed}
