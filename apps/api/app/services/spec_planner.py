"""Spec Planner — decompose a spec into an epic + INVEST user stories (atlas: SDLC refiner).

Adapts Google's ADK `sdlc-user-story-refiner` workflow onto our stack: instead of an ADK
LlmAgent + Spanner, this uses Claude (per-workspace key, via call_llm) grounded in the spec
content, and produces a *validated JSON* plan proposal — an epic plus user stories, each with
As-a/I-want/So-that, a BDD (Given/When/Then) acceptance-criteria set, priority, and INVEST
notes — plus the clarifying questions a human should answer to close gaps (persona / goal /
value / edge cases). PROPOSE-ONLY: this never creates issues; a human confirms, then the
create path runs (matches decision doc 01461875 — "planner questions gate issue creation").

v1 is single-pass (read the spec -> propose). The multi-turn clarifying loop layers on top by
feeding prior Q&A back into `answers`.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from . import structured_output, ai_stage_resolver
from .llm import call_llm, stream_llm

logger = logging.getLogger(__name__)

SYSTEM = (
    "You are an expert Agile Product Owner and technical planner. You decompose a product spec "
    "into a small epic and a set of INVEST user stories (Independent, Negotiable, Valuable, "
    "Estimable, Small, Testable). Acceptance criteria are written in BDD Given/When/Then form. "
    "You never invent scope the spec doesn't support; where the spec is ambiguous you record a "
    "clarifying question instead of guessing. Output STRICT JSON only — no prose, no code fence."
)


def _extract_json(raw: str) -> Optional[dict]:
    """Pull a JSON object out of the model's reply — delegates to the shared parser."""
    return structured_output.extract_json(raw)


def _normalize(plan: dict) -> dict:
    """Coerce the model's JSON into our stable shape (defensive — bad/missing fields dropped)."""
    epic = plan.get("epic") or {}
    stories_in = plan.get("stories") or plan.get("issues") or []
    stories = []
    for s in stories_in:
        if not isinstance(s, dict):
            continue
        acs = []
        for ac in (s.get("acceptance_criteria") or []):
            if isinstance(ac, dict):
                acs.append({
                    "given": (ac.get("given") or "").strip(),
                    "when": (ac.get("when") or "").strip(),
                    "then": (ac.get("then") or "").strip(),
                })
            elif isinstance(ac, str) and ac.strip():
                acs.append({"text": ac.strip()})
        stories.append({
            "title": (s.get("title") or "").strip(),
            "as_a": (s.get("as_a") or "").strip(),
            "i_want": (s.get("i_want") or "").strip(),
            "so_that": (s.get("so_that") or "").strip(),
            "priority": (s.get("priority") or "normal").strip(),
            "type": (s.get("type") or "user_story").strip(),
            "invest_notes": (s.get("invest_notes") or "").strip(),
            "acceptance_criteria": acs,
        })
    return {
        "epic": {"title": (epic.get("title") or "").strip(),
                 "summary": (epic.get("summary") or "").strip()},
        "stories": [s for s in stories if s["title"]],
        "clarifying_questions": _normalize_questions(plan.get("clarifying_questions")),
    }


def _normalize_questions(raw) -> list[dict]:
    """Coerce clarifying_questions into ``[{question, options, multi}]`` — accepts plain strings
    (legacy) or ``{question, options, multi}`` dicts (MCQ, atlas #310)."""
    out: list[dict] = []
    for q in (raw or []):
        if isinstance(q, str) and q.strip():
            out.append({"question": q.strip(), "options": [], "multi": False})
        elif isinstance(q, dict):
            text = (q.get("question") or q.get("text") or "").strip()
            if not text:
                continue
            opts = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
            out.append({"question": text, "options": opts, "multi": bool(q.get("multi"))})
    return out


def _spec_text(db: Session, document: Document) -> str:
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == document.current_revision_id).first())
    return (rev.content_text if rev else "") or ""


def _build_user(title: str, content: str, answers: Optional[list[dict]]) -> str:
    """The user prompt: the spec, any prior clarifying Q&A, and the strict-JSON contract."""
    prior = ""
    if answers:
        qa = "\n".join(f"Q: {a.get('question','')}\nA: {a.get('answer','')}" for a in answers)
        prior = f"\nClarifications already provided by the human (honor these):\n{qa}\n"
    return (
        f"Spec titled \"{title}\":\n\"\"\"\n{content}\n\"\"\"\n{prior}\n"
        "Decompose it into ONE epic and its INVEST user stories. Return JSON exactly of shape:\n"
        "{\n"
        '  "epic": {"title": str, "summary": str},\n'
        '  "stories": [{"title": str, "as_a": str, "i_want": str, "so_that": str,\n'
        '     "priority": "urgent|high|normal|low", "type": "user_story",\n'
        '     "invest_notes": str,\n'
        '     "acceptance_criteria": [{"given": str, "when": str, "then": str}]}],\n'
        '  "clarifying_questions": [{"question": str, "options": [str], "multi": bool}]\n'
        "}\n"
        "Put genuine gaps (persona/goal/value/edge cases the spec leaves open) in "
        "clarifying_questions rather than inventing answers. Since the human answers by clicking, "
        "give each question 2-4 concrete `options` to choose from (empty only when truly open-"
        "ended); set `multi` true when several options can apply. JSON only."
    )


def _unconfigured_reason(db: Session, ws_id) -> str:
    """An ACTIONABLE 'planner not configured' message: name the workspace whose Anthropic key is
    missing (the project's workspace), so the user knows exactly where to set it — the generic
    'set a key in workspace settings' left multi-workspace users guessing which workspace."""
    if not ws_id:
        return ("This spec isn't linked to a workspace with an AI key — open it under a project whose "
                "workspace has an Anthropic key, then plan.")
    name = None
    try:
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == ws_id).first()
        name = getattr(ws, "name", None) or getattr(ws, "slug", None)
    except Exception:  # pragma: no cover — naming is best-effort
        name = None
    where = f"workspace “{name}”" if name else "this project's workspace"
    return (f"The planner isn't configured for {where} — set an Anthropic API key in its AI settings "
            "to enable planning. (The spec writer and planner use that same workspace key, so a spec "
            "you can draft here should also plan once its workspace has the key.)")


def propose_plan(db: Session, document: Document, answers: Optional[list[dict]] = None,
                 model: Optional[str] = None,
                 on_delta: Optional[Callable[[str, str], None]] = None) -> dict:
    """Propose an epic + INVEST user stories for ``document``. ``answers`` = prior
    [{question, answer}] from the clarifying loop (empty on the first pass). Returns
    {enabled, epic, stories, clarifying_questions} — PROPOSE-ONLY, creates nothing.

    Pass ``on_delta(kind, text)`` to stream the model's reasoning ("thinking") and JSON
    ("text") as it is produced (used by ``SpecPlannerEngine`` for live run streaming); the
    parsed plan is unchanged. With no callback this is the single-shot path the sync
    ``/plan`` endpoint uses."""
    content = _spec_text(db, document)
    repository = db.query(Repository).filter(Repository.id == document.repository_id).first()

    # Resolve the planner key by the spec's workspace — the project repo's workspace, else the doc's
    # own (workspace-level specs). This mirrors the spec-WRITER's resolution, so "drafting works but
    # planning says unconfigured" can't happen for a keyed workspace. When it still resolves empty the
    # spec simply belongs to a workspace with no Anthropic key — name it so the fix is obvious.
    ws_id = (repository.workspace_id if repository is not None else None) or getattr(document, "workspace_id", None)
    creds = ai_stage_resolver.effective_creds(db, ws_id, "spec_planner")
    if not creds.api_key:
        return {"enabled": False, "epic": {"title": "", "summary": ""}, "stories": [],
                "clarifying_questions": [], "reason": _unconfigured_reason(db, ws_id)}

    user = _build_user(document.title, content, answers)
    if on_delta is not None:
        raw = stream_llm(SYSTEM, user, model=model or creds.model, api_key=creds.api_key,
                         on_delta=on_delta)
    else:
        raw = call_llm(SYSTEM, user, model=model or creds.model, api_key=creds.api_key)
    plan = _extract_json(raw or "")
    if plan is None:
        return {"enabled": True, "epic": {"title": "", "summary": ""}, "stories": [],
                "clarifying_questions": [], "reason": "The planner returned no usable plan."}
    out = _normalize(plan)
    out["enabled"] = True
    return out
