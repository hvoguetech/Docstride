"""Run file changes — derive the authoritative files/components a run touched (atlas #521, P2).

Deterministic + dependency-free (no LLM): read the run's ``tool_use`` trace events, pull the file
path out of each Edit/Write/MultiEdit/NotebookEdit payload (the same salient keys the run-compare
endpoint uses), normalize it to a repo-relative path, tag it with a lightweight ``component_key``
(the file's directory/module) and an ``is_test`` flag, and persist one :class:`RunFileChange` per
(run, file) linked to the run + the Engineering Memory Record. The component aggregation then
answers "what do we know about component X?" across every record/lesson/run that touched it.
"""

from __future__ import annotations

import logging
import posixpath
import re
from typing import Dict, List, Optional

from sqlalchemy import func, distinct, case
from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, AgentTraceEvent
from ..models.run_file_change import RunFileChange

logger = logging.getLogger(__name__)

# tool_name -> (payload key holding the path, change_kind). Read/Bash/Glob/Grep are NOT file
# mutations, so they are excluded — this is the surface the run CHANGED, not what it looked at.
_WRITE_TOOLS = {
    "Edit": ("file_path", "edit"),
    "MultiEdit": ("file_path", "edit"),
    "Write": ("file_path", "write"),
    "NotebookEdit": ("notebook_path", "edit"),
}

# Path segments that anchor a repo-relative view when a payload carries an absolute path and we
# can't relativize against the run's cwd. We cut at the OUTERMOST (earliest) anchor so the repo
# root is preserved (…/proj/apps/api/app/x.py → apps/api/app/x.py, not app/x.py).
_SRC_ANCHORS = ("/apps/", "/packages/", "/services/", "/app/", "/src/", "/lib/")

_TEST_DIR_RE = re.compile(r"(^|/)(tests?|__tests__|spec)(/)")
_TEST_FILE_RE = re.compile(
    r"(^test_.*\.py$|_test\.py$|\.test\.[jt]sx?$|\.spec\.[jt]sx?$|^conftest\.py$|test.*\.(go|rb)$)"
)


def _normalize_path(raw: str, cwd: Optional[str]) -> Optional[str]:
    """Best-effort repo-relative path from a tool payload path. Relativize against the run's cwd
    when possible, else cut at a known source anchor; leave a clean relative path untouched."""
    if not raw:
        return None
    p = str(raw).strip().replace("\\", "/")
    if not p:
        return None
    if p.startswith("/"):
        c = (cwd or "").replace("\\", "/").rstrip("/")
        if c and (p == c or p.startswith(c + "/")):
            p = p[len(c):].lstrip("/")
        else:
            positions = [i for i in (p.find(a) for a in _SRC_ANCHORS) if i != -1]
            cut = min(positions) if positions else -1
            p = p[cut + 1:] if cut != -1 else p.lstrip("/")
    p = posixpath.normpath(p).lstrip("./")
    return p or None


def component_for(rel_path: str) -> str:
    """The file's module/area — its directory, repo-relative. Files at the root map to '(root)'."""
    d = posixpath.dirname(rel_path or "")
    return d or "(root)"


def is_test_path(rel_path: str) -> bool:
    lower = (rel_path or "").lower()
    if _TEST_DIR_RE.search("/" + lower):
        return True
    return bool(_TEST_FILE_RE.search(posixpath.basename(lower)))


def derive_file_changes(db: Session, run: AgentRun) -> List[Dict]:
    """Distinct files this run edited/wrote, derived from its trace. Each item is
    {file_path, component_key, change_kind, is_test}. A file Written at any point is 'write',
    else 'edit'. Deterministic + ordered by first touch. Never raises."""
    try:
        events = (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.run_id == run.id, AgentTraceEvent.type == "tool_use")
            .order_by(AgentTraceEvent.seq)
            .all()
        )
    except Exception:  # pragma: no cover - derivation is best-effort
        logger.debug("run_files.derive: event query failed for run %s", run.id, exc_info=True)
        return []

    order: List[str] = []
    kinds: Dict[str, str] = {}
    cwd = getattr(run, "cwd", None)
    for e in events:
        spec = _WRITE_TOOLS.get(e.tool_name or "")
        if not spec:
            continue
        payload = e.payload if isinstance(e.payload, dict) else {}
        rel = _normalize_path(payload.get(spec[0]), cwd)
        if not rel:
            continue
        if rel not in kinds:
            order.append(rel)
            kinds[rel] = spec[1]
        elif spec[1] == "write":  # a later Write upgrades an earlier edit to a (re)create
            kinds[rel] = "write"

    return [
        {"file_path": rel, "component_key": component_for(rel),
         "change_kind": kinds[rel], "is_test": is_test_path(rel)}
        for rel in order
    ]


def build_change_digest(db: Session, run: AgentRun, *, max_files: int = 20,
                        max_chars: int = 500, max_total: int = 6000) -> str:
    """A compact, model-friendly view of what the run actually CHANGED, reconstructed from the
    Edit/Write/MultiEdit payloads (old→new snippets, written content). Grounds extraction +
    verification in the real diff rather than tool-call breadcrumbs. Best-effort; never raises."""
    try:
        events = (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.run_id == run.id, AgentTraceEvent.type == "tool_use")
            .order_by(AgentTraceEvent.seq)
            .all()
        )
    except Exception:  # pragma: no cover - best-effort
        return ""

    cwd = getattr(run, "cwd", None)
    seen: set = set()
    parts: List[str] = []
    total = 0
    for e in events:
        tool = e.tool_name or ""
        if tool not in _WRITE_TOOLS:
            continue
        payload = e.payload if isinstance(e.payload, dict) else {}
        rel = _normalize_path(payload.get(_WRITE_TOOLS[tool][0]), cwd)
        if not rel:
            continue
        if rel not in seen:
            if len(seen) >= max_files:
                continue
            seen.add(rel)
        if tool == "Write":
            content = (payload.get("content") or "")[:max_chars]
            snippet = f"WRITE {rel} ({len(payload.get('content') or '')} chars):\n{content}"
        elif tool == "MultiEdit":
            hunks = []
            for ed in (payload.get("edits") or [])[:3]:
                hunks.append(f"  - {(ed.get('old_string') or '')[:200]}\n  + {(ed.get('new_string') or '')[:200]}")
            snippet = f"EDIT {rel} ({len(payload.get('edits') or [])} hunks):\n" + "\n".join(hunks)
        elif tool == "NotebookEdit":
            snippet = f"NOTEBOOK {rel}:\n{(payload.get('new_source') or '')[:max_chars]}"
        else:  # Edit
            old = (payload.get("old_string") or "")[:max_chars]
            new = (payload.get("new_string") or "")[:max_chars]
            snippet = f"EDIT {rel}:\n  - {old}\n  + {new}"
        if total + len(snippet) > max_total:
            break
        parts.append(snippet)
        total += len(snippet)
    return "\n\n".join(parts)


def persist_file_changes(db: Session, run: AgentRun, changes: List[Dict], *,
                         record_document_id=None) -> int:
    """Replace this run's RunFileChange rows with ``changes`` (idempotent re-derive), attributing
    them to the given record. Flushes; the caller owns the commit. Returns rows written."""
    db.query(RunFileChange).filter(RunFileChange.run_id == run.id).delete(synchronize_session=False)
    for c in changes:
        db.add(RunFileChange(
            run_id=run.id,
            record_document_id=record_document_id,
            repository_id=getattr(run, "repository_id", None),
            workspace_id=getattr(run, "workspace_id", None),
            file_path=c["file_path"][:1024],
            component_key=c["component_key"][:512],
            change_kind=c["change_kind"],
            is_test=bool(c["is_test"]),
        ))
    db.flush()
    return len(changes)


# ── component aggregation ("what do we know about component X?") ──────────────────


def list_components(db: Session, repository_id, *, limit: int = 100) -> List[Dict]:
    """The repo's components ranked by how many distinct runs touched each — the map of where
    the agents have been working. Each: {component_key, files, runs, records}."""
    rows = (
        db.query(
            RunFileChange.component_key,
            func.count(distinct(RunFileChange.file_path)),
            func.count(distinct(RunFileChange.run_id)),
            func.count(distinct(RunFileChange.record_document_id)),
        )
        .filter(RunFileChange.repository_id == repository_id)
        .group_by(RunFileChange.component_key)
        .order_by(func.count(distinct(RunFileChange.run_id)).desc(), RunFileChange.component_key)
        .limit(limit)
        .all()
    )
    return [
        {"component_key": ck, "files": int(nf or 0), "runs": int(nr or 0), "records": int(nd or 0)}
        for ck, nf, nr, nd in rows
    ]


def component_knowledge(db: Session, repository_id, component_key: str, *,
                        lesson_limit: int = 20) -> Dict:
    """Everything known about a component: the files touched, the Engineering Memory Records that
    cover it, the runs that worked it, and the lessons distilled from those runs (promoted first)."""
    from ..models.document import Document, ContextStatus
    from ..models.run_lesson import RunLesson

    files = (
        db.query(RunFileChange)
        .filter(RunFileChange.repository_id == repository_id,
                RunFileChange.component_key == component_key)
        .order_by(RunFileChange.file_path)
        .all()
    )
    record_ids = {f.record_document_id for f in files if f.record_document_id}
    run_ids = {f.run_id for f in files if f.run_id}

    records = []
    if record_ids:
        records = (
            db.query(Document)
            .filter(Document.id.in_(record_ids), Document.context_status == ContextStatus.active)
            .order_by(Document.updated_at.desc())
            .all()
        )

    lessons = []
    if record_ids or run_ids:
        # promoted first (they feed runs), then proposed; newest within each.
        status_rank = case((RunLesson.status == "promoted", 0), else_=1)
        lessons = (
            db.query(RunLesson)
            .filter((RunLesson.record_document_id.in_(record_ids) if record_ids else False)
                    | (RunLesson.source_run_id.in_(run_ids) if run_ids else False))
            .order_by(status_rank, RunLesson.created_at.desc())
            .limit(lesson_limit)
            .all()
        )

    return {
        "component_key": component_key,
        "repository_id": str(repository_id),
        "files": [
            {"file_path": f.file_path, "change_kind": f.change_kind, "is_test": f.is_test,
             "run_id": str(f.run_id), "record_document_id": str(f.record_document_id)
             if f.record_document_id else None}
            for f in files
        ],
        "records": [{"id": str(d.id), "title": d.title} for d in records],
        "run_ids": [str(r) for r in run_ids],
        "lessons": [
            {"id": str(l.id), "lesson": l.lesson, "trigger": l.trigger,
             "unit_type": l.unit_type, "status": l.status}
            for l in lessons
        ],
    }
