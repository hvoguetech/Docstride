"""Coding graph — a runnable LangGraph that delegates a task to a `claude -p` E2B run (M5).

The concrete assembly of ``coding_delegation.make_coding_node`` into a graph the ``langgraph``
runtime can execute: ``START → code → END``. The ``code`` node dispatches a sandboxed coding run
and **interrupts** (the graph pauses, ``waiting``) until that run completes and the capture
bridge resumes the graph with the result. Deliberately minimal — a real pipeline would add
``plan``/``review``/``reflect`` nodes around it, but this proves the brain↔hands loop end to end.
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import StateGraph, START, END


class CodingState(TypedDict, total=False):
    prompt: str
    coding_run_id: str      # the child claude -p run the code-node dispatched
    coding_result: dict     # {result, is_error} injected on resume


def build_coding_graph(coding_node):
    """START → code (delegate + interrupt) → END. ``coding_node`` is
    ``coding_delegation.make_coding_node(...)`` bound to a repo + graph run."""
    g = StateGraph(CodingState)
    g.add_node("code", coding_node)
    g.add_edge(START, "code")
    g.add_edge("code", END)
    return g
