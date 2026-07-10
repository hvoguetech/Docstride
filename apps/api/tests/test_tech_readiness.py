"""Unit tests for the deterministic tech-readiness analyzer (pure — no DB, no LLM)."""
from __future__ import annotations

from app.services.spec_advisor import summarize
from app.services.tech_readiness import analyze_text


def test_missing_elements_become_gap_findings_with_link_action():
    text = "## Overview\nWe build a widget with an API endpoint returning a JSON response."
    findings = analyze_text(text)
    by = {f["check_key"]: f for f in findings}

    # "api"/"endpoint"/"response" present → resolved.
    assert by["tech.api_contract"]["status"] == "ok"
    assert by["tech.api_contract"]["action"]["action_type"] == "none"

    # No state machine / data model / NFRs mentioned → gaps with a grounding action.
    assert by["tech.state_machine"]["status"] == "gap"
    assert by["tech.state_machine"]["dimension"] == "tech_readiness"
    assert by["tech.state_machine"]["action"]["action_type"] == "link_doc"

    for f in findings:
        if f["status"] == "gap":
            assert f["action"]["text"]
            assert f["action"]["action_type"] == "link_doc"


def test_all_elements_resolved_when_text_covers_them():
    text = (
        "Data model with entities and a schema. A state machine with transitions and lifecycle. "
        "An API endpoint with a request/response contract. Depends on an external service integration. "
        "Error handling with retry and timeout fallback. Performance/latency and security NFRs."
    )
    findings = analyze_text(text)
    assert all(f["status"] == "ok" for f in findings)
    assert all(f["dimension"] == "tech_readiness" for f in findings)


def test_tech_findings_flow_through_the_advisor_summary():
    s = summarize(analyze_text("Just goals and background fluff, no implementation detail."))
    assert "tech_readiness" in s["by_dimension"]
    assert s["overall_status"] == "gap"
    assert s["by_dimension"]["tech_readiness"]["gap"] >= 1
