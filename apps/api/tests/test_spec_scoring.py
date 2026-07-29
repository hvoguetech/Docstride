"""Advisory spec attribute scoring (bead h0t, docs/spec-attribute-scoring-plan.md).

Tests OUR scoring logic: prompt → parse → clamp → span-verify → upsert, and the on-demand
endpoint. The LLM boundary (spec_scoring.call_llm) is monkeypatched — the established idiom.
We drive score_document(db, ...) with the test session (savepoint-isolated); the own-session
run_scoring_for_document() entry point is intentionally NOT called here (it would escape the
test transaction)."""

import json

import pytest

from app.core.config import settings
from app.models.document import DocumentRevision
from app.models.spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from app.services import spec_scoring

CONTENT = (
    "The login flow MUST validate the OTP within 30 seconds. "
    "Out of scope: single sign-on. "
    "Depends on the CUSTOMER_CREATED event emitted by the Payment SERVICE."
)


def _set_content(db, doc, text=CONTENT):
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = text
    db.flush()
    return rev


def _canned(scores=None, spans=None):
    """Build a model response JSON covering all attributes."""
    scores = scores or {a: 70 for a in SPEC_QUALITY_ATTRIBUTES}
    spans = spans or {a: "validate the OTP within 30 seconds" for a in SPEC_QUALITY_ATTRIBUTES}
    obj = {
        a: {"score": scores[a], "rationale": f"{a} reason", "source_span": spans[a]}
        for a in SPEC_QUALITY_ATTRIBUTES
    }
    return json.dumps(obj)


@pytest.fixture(autouse=True)
def _enable(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(settings, "SPEC_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)


def _mock_llm(monkeypatch, raw):
    monkeypatch.setattr(spec_scoring, "call_llm", lambda system, user, model=None, api_key=None, **kw: raw)


def test_scores_one_row_per_attribute(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    _set_content(db, doc)
    _mock_llm(monkeypatch, _canned())

    summary = spec_scoring.score_document(db, doc)
    assert summary["scored"] == len(SPEC_QUALITY_ATTRIBUTES)

    rows = db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).all()
    assert {r.attribute for r in rows} == set(SPEC_QUALITY_ATTRIBUTES)
    assert all(r.score == 70 for r in rows)
    assert all(r.revision_id == doc.current_revision_id for r in rows)
    # spans are real substrings → verified
    assert all(r.span_verified for r in rows)


def test_rescoring_same_revision_upserts(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    _set_content(db, doc)
    _mock_llm(monkeypatch, _canned())
    spec_scoring.score_document(db, doc)

    # Re-score with new values; must update in place, not duplicate.
    _mock_llm(monkeypatch, _canned(scores={a: 42 for a in SPEC_QUALITY_ATTRIBUTES}))
    spec_scoring.score_document(db, doc)

    rows = db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).all()
    assert len(rows) == len(SPEC_QUALITY_ATTRIBUTES)  # no duplicates
    assert all(r.score == 42 for r in rows)


def test_scores_are_clamped_and_bad_values_skipped(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    _set_content(db, doc)
    obj = {
        "clarity": {"score": 150, "rationale": "x", "source_span": "validate the OTP within 30 seconds"},
        "completeness": {"score": -5, "rationale": "x", "source_span": "Out of scope: single sign-on"},
        "testability": {"score": "not a number", "rationale": "x", "source_span": "y"},
        # remaining attributes omitted by the model entirely
    }
    _mock_llm(monkeypatch, json.dumps(obj))

    spec_scoring.score_document(db, doc)
    rows = {r.attribute: r for r in db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id)}
    assert rows["clarity"].score == 100      # clamped down
    assert rows["completeness"].score == 0   # clamped up
    assert "testability" not in rows         # non-numeric → skipped, never invented
    assert len(rows) == 2


def test_unverifiable_span_kept_but_flagged(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    _set_content(db, doc)
    _mock_llm(monkeypatch, _canned(spans={a: "this text is not in the document at all" for a in SPEC_QUALITY_ATTRIBUTES}))

    spec_scoring.score_document(db, doc)
    rows = db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).all()
    assert len(rows) == len(SPEC_QUALITY_ATTRIBUTES)   # still scored (advisory)
    assert all(not r.span_verified for r in rows)      # but span marked unverified


def test_disabled_is_noop(db, make_spec_doc, monkeypatch):
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", False, raising=False)
    assert spec_scoring.is_enabled() is False


def test_empty_content_scores_nothing(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()  # content_text == ""
    _mock_llm(monkeypatch, _canned())
    summary = spec_scoring.score_document(db, doc)
    assert summary.get("scored", 0) == 0
    assert db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).count() == 0


# ── endpoint ──────────────────────────────────────────────────────────────────

def _base(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_on_demand_endpoint_returns_report(client, db, owner, repo, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    _set_content(db, doc)
    _mock_llm(monkeypatch, _canned(scores={a: 80 for a in SPEC_QUALITY_ATTRIBUTES}))

    resp = client.post(f"{_base(owner, repo, doc)}/quality-score")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["aggregate"] == 80
    assert len(body["scores"]) == len(SPEC_QUALITY_ATTRIBUTES)

    # GET returns the same persisted scores.
    got = client.get(f"{_base(owner, repo, doc)}/quality-scores")
    assert got.status_code == 200
    assert len(got.json()["scores"]) == len(SPEC_QUALITY_ATTRIBUTES)


def test_get_scores_empty_before_scoring(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    resp = client.get(f"{_base(owner, repo, doc)}/quality-scores")
    assert resp.status_code == 200
    assert resp.json()["scores"] == []
    assert resp.json()["aggregate"] is None
