"""Classify an acceptance criterion into a verify strategy (atlas #337).

The verify engine branches by AC type: functional API ACs → generated executable HTTP
cases (schemathesis/httpx), UI ACs → live browser drive/judge (Playwright), performance →
load test, security-abstract → scanner, and anything not automatically verifiable →
``manual`` (surfaced to a human, NEVER given a shallow fake test — guardrail #4 of epic #336).

v1 is deterministic heuristics over the AC text + its category, with an OPTIONAL LLM tie-break
for genuinely ambiguous cases (injected, so the default path is offline + testable). The rule
of thumb: only route to an automated strategy when a clear signal says it's checkable that way;
otherwise fall back to ``manual`` rather than guess. Being honestly "manual" beats a false
green.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional


class VerifyStrategy(str, Enum):
    api_tests = "api_tests"          # generated executable HTTP cases (schemathesis/httpx)
    ui_judge = "ui_judge"            # browser drive / live judge (Playwright)
    load_test = "load_test"          # performance under load
    security_scan = "security_scan"  # abstract security properties (scanner)
    manual = "manual"                # not auto-verifiable — a human decides


@dataclass
class Classification:
    strategy: VerifyStrategy
    reason: str

    @property
    def auto_verifiable(self) -> bool:
        return self.strategy is not VerifyStrategy.manual


# ── heuristic signals (word-boundary, case-insensitive) ─────────────────────────
_API = re.compile(
    r"\b(api|endpoint|route|request|response|payload|webhook|json|"
    r"get|post|put|patch|delete|status code|http|20\d|40\d|50\d)\b", re.I)
_UI = re.compile(
    r"\b(button|click|tap|page|screen|form|field|display|displayed|render|rendered|"
    r"navigat\w*|modal|dialog|shown|visible|layout|scroll|dropdown|tooltip)\b", re.I)
_PERF = re.compile(
    r"\b(latenc\w*|throughput|concurren\w*|under load|load test|p9\d|"
    r"requests? per second|rps|within \d+\s?(ms|milliseconds|seconds?)|performance|scale to)\b", re.I)
_SEC_ABSTRACT = re.compile(
    r"\b(encrypt\w*|at rest|in transit|vulnerab\w*|injection|xss|csrf|ssrf|"
    r"secret\w*|hashed|owasp|pen[- ]?test)\b", re.I)
_AUTHZ = re.compile(
    r"\b(only\s+\w+\s+(can|may|should)|unauthori[sz]ed|forbidden|permission|"
    r"\brole\b|not allowed|401|403|access denied|admin[- ]only)\b", re.I)
# Language that signals a subjective/non-testable expectation.
_VAGUE = re.compile(
    r"\b(intuitive|easy to use|user[- ]friendly|looks good|nice|clean|polished|"
    r"delightful|fast enough|snappy|reasonable|appropriate|as expected|makes sense)\b", re.I)


def classify_ac(text: str, category: Optional[str] = None,
                llm: Optional[Callable[[str, Optional[str]], Optional[str]]] = None) -> Classification:
    """Route an acceptance criterion to a verify strategy.

    ``category`` is the AC's ``ACCategory`` value (functional/performance/security/ux) used as a
    prior. ``llm`` is an optional tie-breaker ``(text, category) -> strategy-name`` consulted ONLY
    when heuristics are inconclusive; without it, ambiguous ACs resolve to ``manual`` (honest).
    """
    t = (text or "").strip()
    cat = (category or "").strip().lower()
    if not t:
        return Classification(VerifyStrategy.manual, "empty acceptance criterion")

    # 1. Subjective/vague wording is never auto-verifiable — don't fake a test for it.
    if _VAGUE.search(t):
        return Classification(VerifyStrategy.manual,
                              "subjective/qualitative wording — needs human judgement")

    # 2. Category priors first (explicit intent beats keyword guessing).
    if cat == "performance" or _PERF.search(t):
        return Classification(VerifyStrategy.load_test, "performance criterion — load test")
    if cat == "security":
        # Authz ("only admins can…") is testable via HTTP 401/403; abstract security isn't.
        if _AUTHZ.search(t) and _API.search(t):
            return Classification(VerifyStrategy.api_tests, "authorization rule — HTTP 401/403 cases")
        return Classification(VerifyStrategy.security_scan, "security property — scanner")
    if cat == "ux":
        return (Classification(VerifyStrategy.ui_judge, "UX criterion with concrete UI behavior")
                if _UI.search(t) else
                Classification(VerifyStrategy.manual, "UX criterion without a checkable UI behavior"))

    # 3. Signal-based routing for functional / uncategorized ACs.
    api, ui = bool(_API.search(t)), bool(_UI.search(t))
    if _AUTHZ.search(t) and api:
        return Classification(VerifyStrategy.api_tests, "authorization rule — HTTP 401/403 cases")
    if api and not ui:
        return Classification(VerifyStrategy.api_tests, "API behavior — executable HTTP cases")
    if ui and not api:
        return Classification(VerifyStrategy.ui_judge, "UI behavior — browser drive")
    if _PERF.search(t):
        return Classification(VerifyStrategy.load_test, "performance criterion — load test")

    # 4. Ambiguous (both/neither signal): optional LLM tie-break, else honest manual.
    if llm is not None:
        choice = (llm(t, category) or "").strip().lower()
        for s in VerifyStrategy:
            if choice == s.value:
                return Classification(s, "LLM tie-break on an ambiguous criterion")
    return Classification(VerifyStrategy.manual,
                          "ambiguous — no clear API/UI signal; routed to human classification")
