"""Spec structure analysis — required-element coverage per spec type (bead 94h, Notion #4)."""

import json

import pytest

from app.core.config import settings
from app.models.document import DocumentRevision
from app.models.document_category import DocumentCategory, ContextType
from app.models.spec_structure import SpecStructureCheck
from app.services import spec_structure

BACKEND_KEYS = [e["key"] for e in spec_structure.RUBRICS["backend-dev"]]
CONTENT = "## Goal\nBuild the thing.\n## API contract\nPOST /x returns 201."


@pytest.fixture(autouse=True)
def _enable(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k", raising=False)
    monkeypatch.setattr(settings, "SPEC_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)


def _backend_doc(db, make_spec_doc):
    cat = DocumentCategory(slug="backend-dev", name="Backend Development Spec",
                           default_context_type=ContextType.durable_knowledge, is_builtin=True)
    db.add(cat); db.flush()
    doc = make_spec_doc()
    doc.category_id = cat.id
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = CONTENT
    db.flush()
    return doc


def _canned(present_keys):
    obj = {}
    for k in BACKEND_KEYS:
        if k in present_keys:
            obj[k] = {"status": "present", "rationale": "covered", "source_span": "Build the thing.", "suggestion": ""}
        else:
            obj[k] = {"status": "missing", "rationale": "absent", "source_span": "", "suggestion": f"Add a {k} section."}
    return json.dumps(obj)


def test_get_rubric_backend_and_fallback():
    slug, rubric = spec_structure.get_rubric("backend-dev")
    assert slug == "backend-dev" and len(rubric) == 13
    slug2, rubric2 = spec_structure.get_rubric("nope")
    assert slug2 == "default" and len(rubric2) >= 4


def test_analyze_records_per_element_status(db, make_spec_doc, monkeypatch):
    doc = _backend_doc(db, make_spec_doc)
    monkeypatch.setattr(spec_structure, "call_llm",
                        lambda system, user, model=None, api_key=None, **kw: _canned({"goal", "api_contract"}))
    summary = spec_structure.analyze_document(db, doc)
    assert summary["checked"] == 13 and summary["rubric"] == "backend-dev"

    rows = {c.element_key: c for c in db.query(SpecStructureCheck).filter(SpecStructureCheck.document_id == doc.id)}
    assert set(rows) == set(BACKEND_KEYS)
    assert rows["goal"].status == "present"
    assert rows["api_contract"].status == "present"
    assert rows["permissions"].status == "missing"
    assert rows["permissions"].suggestion  # gap carries a concrete suggestion
    assert all(r.prompt_key == "spec.structure" for r in rows.values())


def test_reanalyze_upserts(db, make_spec_doc, monkeypatch):
    doc = _backend_doc(db, make_spec_doc)
    monkeypatch.setattr(spec_structure, "call_llm",
                        lambda *a, **k: _canned({"goal"}))
    spec_structure.analyze_document(db, doc)
    monkeypatch.setattr(spec_structure, "call_llm",
                        lambda *a, **k: _canned({"goal", "data_model", "tests_expected"}))
    spec_structure.analyze_document(db, doc)
    rows = db.query(SpecStructureCheck).filter(SpecStructureCheck.document_id == doc.id).all()
    assert len(rows) == 13  # upsert, not duplicate
    present = {r.element_key for r in rows if r.status == "present"}
    assert present == {"goal", "data_model", "tests_expected"}


def test_disabled_no_key_noops(db, make_spec_doc, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None, raising=False)
    doc = _backend_doc(db, make_spec_doc)
    called = {"n": 0}
    monkeypatch.setattr(spec_structure, "call_llm", lambda *a, **k: called.__setitem__("n", 1) or "{}")
    summary = spec_structure.analyze_document(db, doc)
    assert summary["checked"] == 0 and called["n"] == 0


# ── endpoint ──────────────────────────────────────────────────────────────────

def test_structure_endpoint_shape_before_analysis(client, db, owner, repo, make_spec_doc):
    cat = DocumentCategory(slug="backend-dev", name="Backend Development Spec",
                           default_context_type=ContextType.durable_knowledge, is_builtin=True)
    db.add(cat); db.flush()
    doc = make_spec_doc()
    doc.category_id = cat.id
    db.flush()
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/structure")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["category_slug"] == "backend-dev"
    assert body["total"] == 13 and body["present"] == 0 and body["analyzed"] is False
    assert {e["key"] for e in body["elements"]} == set(BACKEND_KEYS)
    # No LLM analysis + no matching sections → deterministic "missing" per element (atlas #372).
    assert all(e["status"] == "missing" for e in body["elements"])
    assert all("required" in e for e in body["elements"])
