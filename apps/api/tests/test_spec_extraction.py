"""Tests for the spec-extraction agent (c6g.7 + PRD→test_case_spec, plan §2/§9).

The LLM boundary (services.spec_extraction.call_llm) is monkeypatched to a canned
JSON response — the repo's standard external-call test idiom.
"""

import json

import pytest

from app.models.document import (
    Document, DocumentRevision, SpecSection, AcceptanceCriterion, ACStatus,
)
from app.models.test_case_spec import TestCaseSpec
from app.services import spec_extraction

_DOC_TEXT = (
    "The system must allow users to log in with email and password. "
    "The login endpoint must reject invalid credentials with a 401 response. "
    "Reports must export to CSV within five seconds."
)

# Two verified items (spans are verbatim substrings) + one hallucinated AC (span
# absent from the doc) that must be dropped by the evidence guardrail.
_LLM_JSON = json.dumps({
    "doc_purpose": "prd",
    "sections": [{
        "title": "Authentication",
        "acceptance_criteria": [
            {"description": "Users can log in with email and password",
             "category": "functional",
             "verification_method": "automated:tests/test_auth.py::test_login",
             "source_span": "log in with email and password"},
            {"description": "Supports OAuth single sign-on",
             "category": "functional", "verification_method": "manual",
             "source_span": "OAuth single sign-on via Google Workspace"},  # NOT in doc → dropped
        ],
        "test_case_specs": [
            {"title": "Login rejects invalid credentials",
             "steps": "given bad creds, when login, then 401",
             "category": "functional",
             "verifies": "Users can log in with email and password",
             "source_span": "reject invalid credentials with a 401 response"},
        ],
    }],
})


@pytest.fixture()
def doc_with_content(db, repo, owner):
    doc = Document(repository_id=repo.id, title="Login PRD", author_id=owner.id, readiness="draft")
    db.add(doc)
    db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="<p></p>",
        content_text=_DOC_TEXT,
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


@pytest.fixture()
def repoless_doc(db, owner):
    """A workspace spec with no repository — repository_id is None (mirrors a /spec draft)."""
    doc = Document(repository_id=None, title="Order Management Spec", author_id=owner.id,
                   readiness="draft")
    db.add(doc)
    db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="<p></p>",
        content_text=_DOC_TEXT,
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


def test_repoless_spec_skips_test_cases_and_commits(db, repoless_doc, monkeypatch):
    """Regression: a repo-less spec must persist ACs/sections WITHOUT staging null-repo test cases.

    test_case_specs.repository_id is NOT NULL; staging one for a repo-less doc used to detonate at
    the caller's commit and roll back the whole drafted revision → a blank spec (the /spec bug).
    """
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(repoless_doc.title, _DOC_TEXT)
    summary = spec_extraction.persist_extraction(db, repoless_doc, parsed)
    db.commit()  # the poisoning failure would surface here, not at persist_extraction

    assert summary["specs_created"] == 0                       # no test cases for a repo-less spec
    assert summary["acs_created"] == 1                         # ACs still persist
    assert db.query(TestCaseSpec).filter(
        TestCaseSpec.document_id == repoless_doc.id).count() == 0
    assert db.query(AcceptanceCriterion).join(
        SpecSection, AcceptanceCriterion.section_id == SpecSection.id
    ).filter(SpecSection.document_id == repoless_doc.id).count() == 1


def test_call_llm_disabled_without_key(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)   # don't depend on the machine's env
    from app.services.llm import call_llm, is_enabled
    assert is_enabled() is False
    assert call_llm("s", "u") is None


def test_extract_and_persist_drops_hallucinations(db, doc_with_content, monkeypatch):
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(doc_with_content.title, _DOC_TEXT)
    summary = spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()

    # Only the verbatim-anchored AC survives; the OAuth one is dropped.
    assert summary["acs_created"] == 1
    assert summary["specs_created"] == 1
    assert summary["dropped"] >= 1

    acs = db.query(AcceptanceCriterion).join(
        SpecSection, AcceptanceCriterion.section_id == SpecSection.id
    ).filter(SpecSection.document_id == doc_with_content.id).all()
    assert len(acs) == 1
    ac = acs[0]
    assert ac.description == "Users can log in with email and password"
    assert ac.status == ACStatus.not_met                     # agent never marks met
    assert ac.verification_method == "automated:tests/test_auth.py::test_login"


def test_persist_extraction_idempotent_on_rerun(db, doc_with_content, monkeypatch):
    """atlas #378: a second extraction pass over the same body must not duplicate ACs."""
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(doc_with_content.title, _DOC_TEXT)

    first = spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()
    second = spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()

    assert first["acs_created"] == 1
    assert second["acs_created"] == 0            # idempotent — no duplicate on re-run
    acs = db.query(AcceptanceCriterion).join(
        SpecSection, AcceptanceCriterion.section_id == SpecSection.id
    ).filter(SpecSection.document_id == doc_with_content.id).all()
    assert len(acs) == 1


def test_ac_deduped_across_sections(db, doc_with_content):
    """atlas #378: the same criterion under a DIFFERENTLY-titled section is not duplicated, and a
    section whose only AC is a duplicate is not created."""
    span = "log in with email and password"          # verbatim substring of _DOC_TEXT
    desc = "Users can log in with email and password"

    def parsed(title):
        return {"sections": [{
            "title": title,
            "acceptance_criteria": [{
                "description": desc, "category": "functional",
                "verification_method": "manual", "source_span": span,
            }],
            "test_case_specs": [],
        }]}

    spec_extraction.persist_extraction(db, doc_with_content, parsed("Authentication"))
    db.flush()
    second = spec_extraction.persist_extraction(db, doc_with_content, parsed("Login (dup heading)"))
    db.flush()

    assert second["acs_created"] == 0            # same criterion, other section → deduped
    acs = db.query(AcceptanceCriterion).join(
        SpecSection, AcceptanceCriterion.section_id == SpecSection.id
    ).filter(SpecSection.document_id == doc_with_content.id).all()
    assert len(acs) == 1
    sections = db.query(SpecSection).filter(SpecSection.document_id == doc_with_content.id).all()
    assert [s.title for s in sections] == ["Authentication"]   # dup-only section not created


def test_empty_sections_pruned_on_reextract(db, doc_with_content):
    """atlas #263: a re-extraction that drops a criterion prunes the stale AC AND the now-empty
    extraction-created section, so the "N ACs across M sections" count stops inflating M."""
    def parsed(title, desc, span):
        return {"sections": [{
            "title": title,
            "acceptance_criteria": [{
                "description": desc, "category": "functional",
                "verification_method": "manual", "source_span": span,
            }],
            "test_case_specs": [],
        }]}

    # First parse: section "Authentication" with the login AC.
    spec_extraction.persist_extraction(
        db, doc_with_content,
        parsed("Authentication", "Users can log in with email and password",
               "log in with email and password"))
    db.flush()

    # Second parse: a different section + criterion; the login AC is absent this time.
    summary = spec_extraction.persist_extraction(
        db, doc_with_content,
        parsed("Reporting", "Reports export to CSV within five seconds",
               "export to CSV within five seconds"))
    db.flush()

    assert summary["pruned"] >= 1              # the stale login AC was pruned
    assert summary["sections_pruned"] >= 1     # its now-empty "Authentication" section too
    sections = db.query(SpecSection).filter(SpecSection.document_id == doc_with_content.id).all()
    assert [s.title for s in sections] == ["Reporting"]   # empty section gone, only live one remains
    acs = db.query(AcceptanceCriterion).join(
        SpecSection, AcceptanceCriterion.section_id == SpecSection.id
    ).filter(SpecSection.document_id == doc_with_content.id).all()
    assert [a.description for a in acs] == ["Reports export to CSV within five seconds"]


def test_test_case_spec_is_proposed_and_linked(db, doc_with_content, monkeypatch):
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(doc_with_content.title, _DOC_TEXT)
    spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()

    specs = db.query(TestCaseSpec).filter(TestCaseSpec.document_id == doc_with_content.id).all()
    assert len(specs) == 1
    spec = specs[0]
    assert spec.status == "proposed"             # human confirms later
    assert spec.authored_by_type == "agent"
    assert spec.source_span == "reject invalid credentials with a 401 response"
    assert spec.acceptance_criterion_id is not None   # linked to the AC it verifies


def test_persist_is_idempotent_on_rerun(db, doc_with_content, monkeypatch):
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(doc_with_content.title, _DOC_TEXT)
    spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()
    second = spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()
    assert second["acs_created"] == 0
    assert second["specs_created"] == 0
    assert db.query(TestCaseSpec).filter(TestCaseSpec.document_id == doc_with_content.id).count() == 1


def test_confirm_spec_is_human_only(client, db, doc_with_content, owner, agent_user, monkeypatch):
    monkeypatch.setattr(spec_extraction, "call_llm", lambda *a, **k: _LLM_JSON)
    parsed = spec_extraction.extract_from_text(doc_with_content.title, _DOC_TEXT)
    spec_extraction.persist_extraction(db, doc_with_content, parsed)
    db.flush()
    spec = db.query(TestCaseSpec).filter(TestCaseSpec.document_id == doc_with_content.id).first()
    owner_name = owner.username
    base = f"/api/v1/repos/{owner_name}/{db.query(type(doc_with_content.repository)).get(doc_with_content.repository_id).name}"

    # An agent cannot confirm (human-owned transition).
    client.set_user(agent_user)
    r_agent = client.patch(f"{base}/documents/{doc_with_content.id}/test-case-specs/{spec.id}",
                           json={"status": "confirmed"})
    assert r_agent.status_code == 403

    # The human owner can.
    client.set_user(owner)
    r_human = client.patch(f"{base}/documents/{doc_with_content.id}/test-case-specs/{spec.id}",
                           json={"status": "confirmed"})
    assert r_human.status_code == 200, r_human.text
    assert r_human.json()["status"] == "confirmed"
