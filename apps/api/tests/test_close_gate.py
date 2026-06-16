"""AC-at-close enforcement on gate_checker.check_transition (F16 back door).

These exercise the service directly (no HTTP) — the same checker both REST and
bead close paths call. The invariant under test: a spec-linked issue may only
close when every linked acceptance criterion is met-with-evidence (or waived),
and the no-gate-row baseline still blocks rather than silently allows.
"""

from app.services.gate_checker import gate_checker
from app.models.document import ACStatus
from app.models.gate import TransitionGate


def test_close_blocked_when_ac_not_met(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is False
    types = {b["condition"] for b in result["blockers"]}
    assert "all_acceptance_criteria_met" in types


def test_close_blocked_when_met_without_evidence(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    # status met but evidence is blank -> still blocked
    make_ac(section, status=ACStatus.met, evidence="   ")

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is False
    blocker = next(b for b in result["blockers"] if b["condition"] == "all_acceptance_criteria_met")
    assert blocker["details"]["met_without_evidence"]


def test_close_allowed_when_all_met_with_evidence(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.met, evidence="https://ci.example/run/1")
    make_ac(section, status=ACStatus.waived)  # waived needs no evidence

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is True, result["blockers"]


def test_baseline_blocks_with_no_gate_row_configured(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """The headline F16 fix: with ZERO TransitionGate rows, a spec-linked issue with
    an unmet AC must still be blocked by the baseline invariant — not silently
    allowed (the old no-gate-row bypass)."""
    assert (
        db.query(TransitionGate).count() == 0
    ), "test assumes no gate rows so it proves the baseline, not a configured gate"

    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is False
    assert any(b["gate"] == "baseline_spec_invariant" for b in result["blockers"])


def test_non_spec_issue_unaffected_by_baseline(make_issue, db):
    """An issue with no linked spec/ACs is not spec-gated: the baseline must not
    fire, so ordinary issues still close freely with no configured gate."""
    issue = make_issue()

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is True, result["blockers"]


def test_configured_gate_not_duplicated_by_baseline(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, repo, db
):
    """When a TransitionGate already checks all_acceptance_criteria_met, the baseline
    must not append a duplicate blocker for the same condition."""
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    db.add(
        TransitionGate(
            repository_id=repo.id,
            name="close-gate",
            from_state="*",
            to_state="closed",
            conditions=[{"type": "all_acceptance_criteria_met"}],
            enabled=True,
        )
    )
    db.flush()

    result = gate_checker.check_transition(issue, "closed", db)

    assert result["allowed"] is False
    ac_blockers = [b for b in result["blockers"] if b["condition"] == "all_acceptance_criteria_met"]
    assert len(ac_blockers) == 1, ac_blockers
