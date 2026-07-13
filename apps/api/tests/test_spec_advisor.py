"""Unit tests for the Unified Spec Advisor normalizer (pure — no DB, no LLM).

Exercises the read-time adaptation of spec_scoring + spec_structure rows into the unified
Finding model + summary (spec 185f534d). Uses SimpleNamespace stand-ins for the ORM rows,
since the mappers only read attributes."""
from __future__ import annotations

from types import SimpleNamespace

from app.services.spec_advisor import (
    _quality_findings,
    _structure_findings,
    summarize,
)


def _q(attribute, score, rationale="", span=None):
    return SimpleNamespace(attribute=attribute, score=score, rationale=rationale, evidence_span=span)


def _s(element_key, element_title, status, suggestion="", span=None, category="backend-dev", rationale=""):
    return SimpleNamespace(
        element_key=element_key, element_title=element_title, status=status,
        suggestion=suggestion, evidence_span=span, category_slug=category, rationale=rationale,
    )


def test_quality_scores_map_to_status_bands_and_actions():
    findings = _quality_findings([
        _q("clarity", 90),
        _q("testability", 60, "few criteria are testable"),
        _q("completeness", 30, "missing the failure flows"),
    ])
    by = {f["check_key"]: f for f in findings}

    assert by["quality.clarity"]["status"] == "ok"
    assert by["quality.clarity"]["action"]["action_type"] == "none"

    assert by["quality.testability"]["status"] == "weak"
    assert by["quality.testability"]["action"]["action_type"] == "add_ac"   # AC-oriented attr
    assert by["quality.completeness"]["status"] == "gap"
    assert by["quality.completeness"]["action"]["action_type"] == "edit_section"

    # Every non-ok finding carries a non-none action with text.
    for f in findings:
        if f["status"] != "ok":
            assert f["action"]["action_type"] != "none"
            assert f["action"]["text"]


def test_structure_checks_map_present_weak_missing():
    findings = _structure_findings([
        _s("data_model", "Data model", "present"),
        _s("api_contract", "API contract", "missing", suggestion="Define request/response + errors"),
        _s("state_machine", "State machine", "weak"),
    ])
    by = {f["check_key"]: f for f in findings}

    assert by["structure.data_model"]["status"] == "ok"
    assert by["structure.api_contract"]["status"] == "gap"
    assert by["structure.api_contract"]["action"]["text"] == "Define request/response + errors"
    assert by["structure.state_machine"]["status"] == "weak"
    assert by["structure.state_machine"]["action"]["action_type"] == "edit_section"
    # A gap without a suggestion still gets a generated action.
    gen = _structure_findings([_s("nfr", "Non-functional requirements", "missing")])[0]
    assert gen["action"]["text"] == "Add the Non-functional requirements section"


def test_summary_counts_and_worst_status():
    findings = (
        _quality_findings([_q("clarity", 90), _q("completeness", 30)])
        + _structure_findings([_s("api_contract", "API contract", "missing")])
    )
    s = summarize(findings)
    assert s["overall_status"] == "gap"   # worst wins
    assert s["total"] == 3
    assert s["by_dimension"]["quality"] == {"ok": 1, "weak": 0, "gap": 1}
    assert s["by_dimension"]["structure"] == {"ok": 0, "weak": 0, "gap": 1}


def test_empty_report_is_ok():
    s = summarize([])
    assert s["overall_status"] == "ok"
    assert s["total"] == 0
    assert s["by_dimension"] == {}
