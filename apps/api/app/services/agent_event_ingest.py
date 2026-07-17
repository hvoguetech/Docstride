"""Capture bridge — turn an E2B `claude -p` run's stream-json into AgentTraceEvent (atlas #259).

Closes the memory gap for E2B coding runs: the orchestrator forwards each Claude Code
``--output-format stream-json`` event to the API, and this maps it into the SAME AgentTraceEvent
rows + live SSE frames the in-process coding agent produces (via ``RunEventWriter``). Result: an
E2B run is indistinguishable from an in-process run in the inspector, and its decisions feed the
reflection/episodic-memory loop.

``map_stream_json_event`` is a pure function (no DB) so the mapping is unit-testable; the final
``result`` event is not a row — the run's close/outcome carries it.
"""

from __future__ import annotations

import logging
from typing import List

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000


def _preview(text) -> str | None:
    if text is None:
        return None
    s = str(text)
    return s if len(s) <= _PREVIEW_MAX else s[:_PREVIEW_MAX] + f"\n… [+{len(s) - _PREVIEW_MAX} chars]"


def _tool_summary(inp) -> str:
    if not isinstance(inp, dict):
        return str(inp)
    for key in ("path", "file_path", "command", "pattern"):
        if key in inp:
            return f"{key}={inp[key]}"
    return ", ".join(f"{k}={v}" for k, v in list(inp.items())[:6])


def map_stream_json_event(evt: dict) -> List[dict]:
    """One Claude Code stream-json event → the AgentTraceEvent field-dicts it produces.

    - assistant ``text`` block   → a ``message`` row
    - assistant ``tool_use``     → a ``tool_use`` row (name + input)
    - user ``tool_result``       → a ``tool_result`` row (output, is_error)
    - ``result``                 → nothing (the run outcome/close carries the final answer)
    """
    if not isinstance(evt, dict):
        return []
    etype = evt.get("type")
    rows: List[dict] = []

    if etype == "assistant":
        for block in ((evt.get("message") or {}).get("content") or []):
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text = (block.get("text") or "").strip()
                if text:
                    rows.append({"type": "message", "role": "assistant", "preview": _preview(text)})
            elif btype == "tool_use":
                rows.append({
                    "type": "tool_use", "role": "assistant",
                    "tool_name": block.get("name"),
                    "payload": block.get("input") if isinstance(block.get("input"), dict) else None,
                    "preview": _preview(_tool_summary(block.get("input"))),
                })
    elif etype == "user":
        for block in ((evt.get("message") or {}).get("content") or []):
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            content = block.get("content")
            if isinstance(content, list):  # content can be a list of {type:text,text} blocks
                content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
            rows.append({
                "type": "tool_result", "role": "tool",
                "preview": _preview(content),
                "is_error": bool(block.get("is_error")),
            })
    # "result" and everything else → no row.
    return rows


def ingest_stream_events(db: Session, run: AgentRun, events: list, *, repo_id=None) -> int:
    """Persist a batch of stream-json events as AgentTraceEvent rows (+ live SSE fan-out via
    RunEventWriter). Returns the number of rows written."""
    from . import run_lifecycle
    from .coding_agent_runner import RunEventWriter

    if repo_id is None:
        try:
            repo_id = run_lifecycle.repo_id_for_run(db, run)
        except Exception:
            repo_id = None
    writer = RunEventWriter(db, run, repo_id=repo_id)
    written = 0
    for evt in (events or []):
        for fields in map_stream_json_event(evt):
            writer.write(**fields)
            written += 1
    return written
