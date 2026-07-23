"""Spec-refinement LangGraph — the plan → clarify → refine loop as a durable graph (atlas #259).

The first workflow ported onto the LangGraph runtime (milestone 5). It models the spec_questions
loop as a single **interruptible, resumable** graph instead of a chain of stateless re-launched
runs:

    plan ──(open questions?)──► clarify ──[interrupt: wait for human answers]──► plan ──► … ──► END

``plan`` proposes/refines a plan (folding in any answers so far) and captures its clarifying
questions; when there are open questions the graph **interrupts** — checkpointing its whole state
and pausing — until a human supplies answers, then resumes at ``plan`` with them. Bounded by
``max_rounds`` so it always terminates.

Pure + dependency-injected (``propose`` / ``capture`` callables) so it's unit-testable without a
DB or the LLM; the engine (``langgraph_engine``) wires the real ``spec_planner`` / ``spec_questions``.
"""

from __future__ import annotations

from typing import Callable, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt


class SpecRefineState(TypedDict, total=False):
    answers: list       # [{question, answer}] accumulated across clarify rounds
    plan: dict          # the latest plan proposal
    questions: list     # open clarifying questions from the latest plan
    rounds: int         # planning rounds taken (bounds the loop)


def build_spec_refine_graph(
    propose: Callable[[list], dict],
    capture: Callable[[list], None],
    *,
    max_rounds: int = 3,
):
    """Compile-ready graph. ``propose(answers) -> plan`` (plan carries ``clarifying_questions``);
    ``capture(questions)`` persists them for humans. Returns the uncompiled ``StateGraph`` — the
    caller compiles it with a checkpointer (durability + interrupt/resume)."""

    def plan_node(state: SpecRefineState) -> dict:
        plan = propose(state.get("answers") or []) or {}
        questions = [q for q in (plan.get("clarifying_questions") or []) if q]
        if questions:
            capture(questions)
        return {"plan": plan, "questions": questions, "rounds": state.get("rounds", 0) + 1}

    def route(state: SpecRefineState):
        # Keep clarifying while there are open questions and we haven't hit the round cap.
        if state.get("questions") and state.get("rounds", 0) < max_rounds:
            return "clarify"
        return END

    def clarify_node(state: SpecRefineState) -> dict:
        # Pause here: the graph checkpoints and waits. On resume the human answers arrive as the
        # value of interrupt(); they're folded into `answers` and we re-plan.
        answered = interrupt({"questions": state.get("questions") or []})
        prior = state.get("answers") or []
        return {"answers": prior + list(answered or [])}

    g = StateGraph(SpecRefineState)
    g.add_node("plan", plan_node)
    g.add_node("clarify", clarify_node)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", route, {"clarify": "clarify", END: END})
    g.add_edge("clarify", "plan")
    return g
