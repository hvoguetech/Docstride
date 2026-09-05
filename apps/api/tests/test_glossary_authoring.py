"""Glossary authoring loop (atlas #689): propose 'suggested' definitions for novel domain terms a doc
introduces, skipping already-defined + blocklisted terms; the autopropose policy gate (default off)."""

import pytest

from app.models.document import Document, DocumentRevision
from app.models.term_definition import TermDefinition
from app.models.graph_quality_config import GraphQualityConfig
from app.services import glossary_authoring as ga
from app.services import business_profile as bp, semantica_ingest


@pytest.fixture()
def doc(db, support_ws, owner):
    d = Document(workspace_id=support_ws.id, title="Spec", author_id=owner.id, readiness="draft")
    db.add(d); db.flush()
    rev = DocumentRevision(document_id=d.id, revision_number=1, editor_id=owner.id, title=d.title,
                           content_json={}, content_html="", content_text="The Reconciliation Ledger tracks payouts.")
    db.add(rev); db.flush()
    d.current_revision_id = rev.id; db.flush()
    return d


def _stub_extract(monkeypatch, terms):
    monkeypatch.setattr(bp, "extract_glossary_terms", lambda db, ws, text: terms)


def test_proposes_novel_terms(db, support_ws, doc, monkeypatch):
    _stub_extract(monkeypatch, [{"term": "Reconciliation Ledger", "definition": "Tracks payout reconciliation."}])
    made = ga.propose_terms(db, doc, support_ws.id)
    assert len(made) == 1 and made[0]["term"] == "Reconciliation Ledger"
    row = db.query(TermDefinition).filter(TermDefinition.workspace_id == support_ws.id,
                                          TermDefinition.label == "Reconciliation Ledger").first()
    assert row is not None and row.status == "suggested"


def test_skips_already_defined(db, support_ws, doc, monkeypatch):
    tid = semantica_ingest.term_id_for(str(support_ws.id), "Reconciliation Ledger")
    db.add(TermDefinition(workspace_id=support_ws.id, term_id=tid, label="Reconciliation Ledger",
                          definition="human def", status="verified")); db.flush()
    _stub_extract(monkeypatch, [{"term": "Reconciliation Ledger", "definition": "Tracks payout reconciliation."}])
    made = ga.propose_terms(db, doc, support_ws.id)
    assert made == []                                        # already defined → not re-proposed
    row = db.query(TermDefinition).filter(TermDefinition.workspace_id == support_ws.id,
                                          TermDefinition.term_id == tid).first()
    assert row.status == "verified" and row.definition == "human def"   # untouched


def test_no_llm_returns_empty(db, support_ws, doc, monkeypatch):
    def _raise(*a, **k):
        raise bp.BusinessProfileError("no key")
    monkeypatch.setattr(bp, "extract_glossary_terms", _raise)
    assert ga.propose_terms(db, doc, support_ws.id) == []


def test_maybe_autopropose_default_off(db, support_ws, doc, monkeypatch):
    _stub_extract(monkeypatch, [{"term": "Reconciliation Ledger", "definition": "x"}])
    assert ga.maybe_autopropose(db, doc, support_ws.id) == 0     # default off → nothing


def test_maybe_autopropose_on(db, support_ws, doc, monkeypatch):
    _stub_extract(monkeypatch, [{"term": "Reconciliation Ledger", "definition": "x"}])
    db.add(GraphQualityConfig(workspace_id=support_ws.id, glossary_autopropose=True)); db.flush()
    assert ga.maybe_autopropose(db, doc, support_ws.id) == 1


def test_endpoint_ws(client, support_ws, db, owner, monkeypatch):
    _stub_extract(monkeypatch, [{"term": "Payout Batch", "definition": "A grouped set of payouts."}])
    d = Document(workspace_id=support_ws.id, title="S", author_id=owner.id, readiness="draft")
    db.add(d); db.flush()
    rev = DocumentRevision(document_id=d.id, revision_number=1, editor_id=owner.id, title="S",
                           content_json={}, content_html="", content_text="Payout Batch semantics.")
    db.add(rev); db.flush(); d.current_revision_id = rev.id; db.flush()
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/{d.id}/glossary-propose-terms")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1
