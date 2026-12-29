"""Forward-only decision capture from parsed run transcripts.

Turns the structured ``AskUserQuestion`` results the transcript parser rides along
(``event["decision"] = {questions, answers, annotations}``) into first-class
:class:`~app.models.decision.Decision` rows — one per question, so the Governance surface and the
per-run panel show each choice with the exact options it was made among.

Lossless where the old capture was lossy: multi-select answers and "Other" free-text are preserved
(not flattened to a prose summary). Idempotent by ``(source, source_ref)`` where
``source_ref = "<tool_use_id>#<question_index>"`` — re-ingesting the same transcript updates the
same rows rather than duplicating (matches ``ingest_transcript``'s authoritative-replace contract).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from ..models.decision import Decision


def _parse_ts(ts: Any) -> Optional[datetime]:
    """Best-effort ISO-8601 → aware datetime; ``None`` on anything unparseable."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _normalize_options(raw: Any) -> list[dict]:
    """Keep only the display fields we render — label/description/preview — dropping the rest."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for o in raw:
        if isinstance(o, dict) and o.get("label"):
            out.append({
                "label": o.get("label"),
                "description": o.get("description"),
                "preview": o.get("preview"),
            })
    return out


def _parse_choice(raw: Any, option_labels: set, multi: bool) -> dict:
    """Split the answer into ``{labels: [...], other: "<free text>"}``.

    An answer part that matches a presented option's label is a ``label``; anything else is an
    "Other" free-text response. Handles a list answer (multi-select) or a string (single, or a
    ``", "``-joined multi-select). Empty parts are dropped."""
    if isinstance(raw, list):
        parts = [str(p).strip() for p in raw]
    elif isinstance(raw, str):
        parts = [p.strip() for p in raw.split(", ")] if multi else [raw.strip()]
    elif raw is None:
        parts = []
    else:
        parts = [str(raw).strip()]
    parts = [p for p in parts if p]

    labels = [p for p in parts if p in option_labels]
    others = [p for p in parts if p not in option_labels]
    chosen: dict = {"labels": labels}
    if others:
        chosen["other"] = "; ".join(others)
    return chosen


def capture_transcript_decisions(db: Session, run: AgentRun, parsed_events: list) -> int:
    """Upsert a Decision per AskUserQuestion question found in ``parsed_events``. Returns the count
    of rows written/updated. Call inside ``ingest_transcript``'s transaction, before commit."""
    written = 0
    for ev in parsed_events:
        decision = ev.get("decision")
        if not isinstance(decision, dict):
            continue
        tool_use_id = ev.get("tool_use_id") or ""
        questions = decision.get("questions") or []
        answers = decision.get("answers") or {}
        annotations = decision.get("annotations") or {}
        decided_at = _parse_ts(ev.get("timestamp"))

        for i, q in enumerate(questions):
            if not isinstance(q, dict):
                continue
            prompt = (q.get("question") or "").strip()
            if not prompt:
                continue
            options = _normalize_options(q.get("options"))
            option_labels = {o["label"] for o in options}
            multi = bool(q.get("multiSelect"))
            chosen = _parse_choice(answers.get(prompt), option_labels, multi)
            ann = annotations.get(prompt)
            if isinstance(ann, dict) and ann.get("notes"):
                chosen["notes"] = ann["notes"]

            source_ref = f"{tool_use_id}#{i}"
            row = (
                db.query(Decision)
                .filter(Decision.source == "askuserquestion", Decision.source_ref == source_ref)
                .first()
            )
            if row is None:
                row = Decision(source="askuserquestion", source_ref=source_ref)
                db.add(row)
            row.repository_id = run.repository_id
            row.workspace_id = run.workspace_id
            row.run_id = run.id
            row.header = q.get("header")
            row.prompt = prompt
            row.options = options or None
            row.multi_select = multi
            row.chosen = chosen
            row.status = "decided"
            row.decided_by = run.agent_user_id
            row.decided_at = decided_at
            written += 1

    return written


def _upsert(db: Session, source: str, source_ref: str) -> Decision:
    """Fetch-or-create a Decision by its idempotency key ``(source, source_ref)``."""
    row = (
        db.query(Decision)
        .filter(Decision.source == source, Decision.source_ref == source_ref)
        .first()
    )
    if row is None:
        row = Decision(source=source, source_ref=source_ref)
        db.add(row)
    return row


def record_spec_question_decision(db: Session, question, document) -> None:
    """Dual-write an answered spec clarifying MCQ into ``decisions`` (source ``spec_mcq``).

    Call from the answer endpoint inside its transaction (before commit). Idempotent by the
    question id. An emptied/reopened answer flips the mirror back to ``pending`` so the two stores
    never disagree."""
    row = _upsert(db, "spec_mcq", str(question.id))
    row.repository_id = document.repository_id
    row.workspace_id = document.workspace_id
    row.run_id = None
    row.header = None
    row.prompt = question.question
    opts = [str(o) for o in (question.options or []) if str(o).strip()]
    row.options = [{"label": o, "description": None, "preview": None} for o in opts] or None
    row.multi_select = bool(question.multi)
    if question.answer:
        row.chosen = _parse_choice(question.answer, set(opts), bool(question.multi))
        row.status = "decided"
        row.decided_by = question.answered_by_id
        row.decided_at = question.answered_at
    else:  # reopened / dismissed — no live choice
        row.chosen = None
        row.status = "pending"
        row.decided_by = None
        row.decided_at = None


def record_proposal_decision(db: Session, proposal) -> None:
    """Dual-write a decided :class:`Proposal` into ``decisions`` (source ``proposal``).

    Call from ``decide_proposal`` inside its transaction (before commit), after ``status`` /
    ``decided_by`` / ``decision_reason`` are set. Idempotent by the proposal id. Models the
    accept/reject as the choice, with the proposal's rationale carried through."""
    from datetime import datetime, timezone

    row = _upsert(db, "proposal", str(proposal.id))
    row.repository_id = proposal.repository_id
    row.workspace_id = proposal.workspace_id
    row.run_id = None
    row.header = (proposal.kind or "").replace("_", " ") or None
    row.prompt = proposal.rationale or f"{(proposal.kind or 'proposal').replace('_', ' ')} proposal"
    row.options = [
        {"label": "Accept", "description": "Enact this proposal", "preview": None},
        {"label": "Reject", "description": "Decline with a reason", "preview": None},
    ]
    row.multi_select = False
    label = "Accept" if proposal.status == "accepted" else "Reject"
    row.chosen = {"labels": [label]}
    if proposal.decision_reason:
        row.chosen["notes"] = proposal.decision_reason
    row.rationale = proposal.rationale
    row.status = "decided"
    row.decided_by = proposal.decided_by
    row.decided_at = datetime.now(timezone.utc)


def record_issue_question_decision(db: Session, issue, repository, question, user, *,
                                   choice: Optional[str], text: Optional[str]) -> Decision:
    """Dual-write a person's answer to an agent's question on an issue into ``decisions``
    (source ``issue_question``), linked to the issue.

    ``question`` is the question Comment (``kind='question'``, ``direction='to_person'``); its
    ``meta.options`` are the choices offered. A picked option lands in ``chosen.labels``, free text
    in ``chosen.other`` (no option picked) or ``chosen.notes`` (alongside an option). The question's
    ``notify`` target, when set, is the decision's owner (the person it was put to). Idempotent by
    the question id. Call inside the answer transaction (before commit)."""
    from ..models.user import User

    meta = question.meta or {}
    row = _upsert(db, "issue_question", str(question.id))
    row.issue_id = issue.id
    row.repository_id = issue.repository_id
    row.workspace_id = getattr(repository, "workspace_id", None)
    row.run_id = None
    row.header = f"#{issue.number}"[:255]
    row.prompt = question.body or "(question)"
    opts = [str(o) for o in (meta.get("options") or []) if str(o).strip()]
    row.options = [{"label": o, "description": None, "preview": None} for o in opts] or None
    row.multi_select = False
    chosen: dict = {"labels": [choice] if choice else []}
    if text:
        chosen["notes" if choice else "other"] = text
    row.chosen = chosen
    row.status = "decided"
    row.decided_by = user.id
    row.decided_at = datetime.now(timezone.utc)
    notify = meta.get("notify")
    if notify and row.owner_id is None:
        owner = db.query(User).filter(User.username == notify).first()
        row.owner_id = owner.id if owner is not None else None
    return row
