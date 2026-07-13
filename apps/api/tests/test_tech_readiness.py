"""Unit tests for the tech-readiness analyzer (pure — no DB, no LLM).

Tech-readiness is an LLM judgment (sufficiency + grounding), so there is no deterministic
per-element verdict: the keyword rubric is a retrieval hint only, and until the LLM assessment
exists the dimension reports a single honest "Not assessed" finding.
"""
from __future__ import annotations

from app.services.tech_readiness import mention_hints, tech_findings


def test_mention_hints_flags_keyword_presence_only():
    hints = mention_hints("It exposes an API endpoint with a request/response contract.")
    assert hints["api_contract"] is True
    assert hints["state_machine"] is False           # not mentioned
    assert hints["data_model"] is False
    # A hint per rubric element, all booleans — a retrieval aid, never a status.
    assert set(hints) >= {
        "data_model", "state_machine", "api_contract", "dependencies", "error_handling", "nfr",
    }
    assert all(isinstance(v, bool) for v in hints.values())


def test_tech_findings_is_not_assessed_without_llm():
    findings = tech_findings(None, None)  # db/document unused until the LLM assessment exists
    assert len(findings) == 1
    f = findings[0]
    assert f["dimension"] == "tech_readiness"
    assert f["title"] == "Not assessed"
    assert f["status"] == "weak"                     # neither a false ok nor a false gap
    assert f["detail"]["assessed"] is False
    assert f["action"]["action_type"] == "none"
    # Crucially, NO authoritative per-element (resolved/gap) verdicts are emitted.
    assert f["check_key"] == "tech.__unassessed__"
    for elem in ("data_model", "state_machine", "api_contract"):
        assert elem not in f["check_key"]
