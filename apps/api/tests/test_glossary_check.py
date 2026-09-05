"""Glossary conflict surfacing (atlas #688): coined-synonym (deterministic) + contradiction (LLM,
stubbed) findings, filed as needs_decision open questions on the doc; the autocheck policy gate."""

import types

import pytest

from app.models.document import Document, DocumentRevision, SpecQuestion
from app.models.term_definition import TermDefinition
from app.models.term_alias import TermAlias
from app.models.graph_quality_config import GraphQualityConfig
from app.services import glossary_check as gc
from app.services import ai_stage_resolver
from app.services import llm as llm_mod


@pytest.fixture()
def doc(db, support_ws, owner):
    d = Document(workspace_id=support_ws.id, title="Spec", author_id=owner.id, readiness="draft")
    db.add(d); db.flush()
    rev = DocumentRevision(document_id=d.id, revision_number=1, editor_id=owner.id, title=d.title,
                           content_json={}, content_html="", content_text="")
    db.add(rev); db.flush()
    d.current_revision_id = rev.id; db.flush()
    return d


def _text(db, doc, body):
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = body; db.flush()


def test_coined_synonym_detected(db, support_ws, doc):
    db.add(TermAlias(workspace_id=support_ws.id, alias_term_id="a", canonical_term_id="c",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    _text(db, doc, "The OMS processes every order.")
    findings = gc.check_document(db, doc, support_ws.id)
    kinds = [(f["kind"], f["term"]) for f in findings]
    assert ("coined_synonym", "OMS") in kinds


def test_contradiction_via_llm(db, support_ws, doc, monkeypatch):
    db.add(TermDefinition(workspace_id=support_ws.id, term_id="t:sla", label="SLA",
                          definition="A 99.9% uptime commitment.", status="verified")); db.flush()
    _text(db, doc, "Our SLA means we respond within 24 hours.")
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda *a, **k: types.SimpleNamespace(api_key="k", model="m"))
    monkeypatch.setattr(llm_mod, "call_llm",
                        lambda *a, **k: '{"items":[{"i":0,"contradicts":true,"detail":"uptime vs response time"}]}'.replace("true", "true"))
    findings = gc.check_document(db, doc, support_ws.id)
    assert any(f["kind"] == "contradiction" and f["term"] == "SLA" for f in findings)


def test_file_findings_creates_questions_and_dedupes(db, doc):
    findings = [{"kind": "coined_synonym", "term": "OMS", "detail": "use Order Management System"}]
    n1 = gc.file_findings(db, doc, findings)
    n2 = gc.file_findings(db, doc, findings)   # same → deduped
    assert n1 == 1 and n2 == 0
    q = db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id).first()
    assert q.classification == "needs_decision" and q.question.startswith("[Glossary]")


def test_maybe_autocheck_respects_off(db, support_ws, doc, monkeypatch):
    db.add(TermAlias(workspace_id=support_ws.id, alias_term_id="a", canonical_term_id="c",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    _text(db, doc, "the OMS")
    row = GraphQualityConfig(workspace_id=support_ws.id, glossary_autocheck=False)
    db.add(row); db.flush()
    assert gc.maybe_autocheck(db, doc, support_ws.id) == 0        # autocheck off → nothing filed


def test_maybe_autocheck_on_files(db, support_ws, doc):
    db.add(TermAlias(workspace_id=support_ws.id, alias_term_id="a", canonical_term_id="c",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    _text(db, doc, "the OMS handles orders")
    assert gc.maybe_autocheck(db, doc, support_ws.id) >= 1        # default autocheck on → files the synonym


def test_endpoint_repo(client, support_ws, repo, db, owner, make_spec_doc):
    repo.workspace_id = support_ws.id; db.flush()          # link the repo to the workspace w/ the alias
    db.add(TermAlias(workspace_id=support_ws.id, alias_term_id="a", canonical_term_id="c",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "the OMS processes orders"; db.flush()
    resp = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/glossary-check")
    assert resp.status_code == 200, resp.text
    assert resp.json()["filed"] >= 1
