"""Spec readiness lifecycle transitions (F13/F16).

SPEC_READINESS_TRANSITIONS is the single source of truth for legal moves of
Document.readiness. Illegal moves must be rejected. We test the table + the
_guard_readiness helper directly, and prove the guard fires through a real
endpoint (submit-for-review).
"""

import pytest
from fastapi import HTTPException

from app.models.document import SPEC_READINESS_TRANSITIONS, SpecReadiness
from app.api.documents import _guard_readiness


def test_transition_table_shape():
    # Every reachable target must itself be a known state (no dangling targets).
    states = {s.value for s in SpecReadiness}
    assert set(SPEC_READINESS_TRANSITIONS) <= states
    for targets in SPEC_READINESS_TRANSITIONS.values():
        assert targets <= states

    # 'done' is reachable (F16: previously terminal-unreachable).
    reachable = set().union(*SPEC_READINESS_TRANSITIONS.values())
    assert "done" in reachable
    # in_progress -> done is the legal close path.
    assert "done" in SPEC_READINESS_TRANSITIONS["in_progress"]


@pytest.mark.parametrize(
    "current,target",
    [
        ("draft", "agent_ready"),     # must go through in_review first
        ("draft", "done"),            # cannot jump straight to done
        ("in_review", "in_progress"), # must be agent_ready then claimed
        ("agent_ready", "done"),      # cannot close without working it
        ("needs_rework", "agent_ready"),  # must go back to draft first
        ("done", "draft"),            # only reopen (-> in_progress) is allowed
    ],
)
def test_illegal_transitions_rejected(current, target, make_spec_doc):
    doc = make_spec_doc(readiness=current)
    with pytest.raises(HTTPException) as exc:
        _guard_readiness(doc, target)
    assert exc.value.status_code == 409
    assert current in exc.value.detail and target in exc.value.detail


@pytest.mark.parametrize(
    "current,target",
    [
        ("draft", "in_review"),
        ("in_review", "agent_ready"),
        ("in_review", "needs_rework"),
        ("needs_rework", "draft"),
        ("agent_ready", "in_progress"),
        ("in_progress", "done"),
        ("in_progress", "needs_rework"),
        ("done", "in_progress"),  # reopen
    ],
)
def test_legal_transitions_pass(current, target, make_spec_doc):
    doc = make_spec_doc(readiness=current)
    _guard_readiness(doc, target)  # must not raise


def test_submit_for_review_rejects_illegal_source_state(
    client, repo, make_spec_doc, make_section, make_ac
):
    """Endpoint-level proof: submit-for-review (-> in_review) is only legal from
    'draft'. From 'agent_ready' the readiness guard returns 409."""
    doc = make_spec_doc(readiness="agent_ready")
    section = make_section(doc)
    make_ac(section)  # satisfy the AC bar so the guard is what fails, not the bar

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}/submit-for-review"
    resp = client.post(url, json={})

    assert resp.status_code == 409, resp.text
    assert "Cannot move spec from 'agent_ready'" in resp.json()["detail"]


def test_submit_for_review_legal_from_draft(
    client, repo, make_spec_doc, make_section, make_ac, db
):
    doc = make_spec_doc(readiness="draft")
    section = make_section(doc)
    make_ac(section)  # PM bar: every section needs >=1 AC

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}/submit-for-review"
    resp = client.post(url, json={})

    assert resp.status_code == 200, resp.text
    db.refresh(doc)
    assert doc.readiness == "in_review"


def test_submit_for_review_exempts_prose_sections(
    client, repo, make_spec_doc, make_section, make_ac, db
):
    """Prose/narrative sections (Risks, Open questions, …) with no AC must NOT block submission,
    as long as the requirement sections have ACs (spec #372 — prose carries no testable behavior)."""
    doc = make_spec_doc(readiness="draft")
    req = make_section(doc, title="Data model")   # requirement section
    make_ac(req)                                  # satisfies the bar
    make_section(doc, title="Risks")              # prose — exempt, no AC
    make_section(doc, title="Open questions")     # prose — exempt, no AC

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}/submit-for-review"
    resp = client.post(url, json={})

    assert resp.status_code == 200, resp.text
    db.refresh(doc)
    assert doc.readiness == "in_review"


def test_submit_for_review_still_blocks_requirement_section_without_ac(
    client, repo, make_spec_doc, make_section
):
    """A non-prose (requirement) section with zero ACs still blocks the PM bar."""
    doc = make_spec_doc(readiness="draft")
    make_section(doc, title="Data model")   # requirement, no AC

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}/submit-for-review"
    resp = client.post(url, json={})

    assert resp.status_code == 422
    assert "acceptance criteria" in resp.json()["detail"].lower()
