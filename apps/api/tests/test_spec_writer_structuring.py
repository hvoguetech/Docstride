"""spec_writer must leave a generated spec DECOMPOSED into SpecSection + draft AcceptanceCriterion
rows (atlas #366) — not a single body blob. Structuring runs inline on the writer's own session:
it prefers span-verified LLM extraction, falls back to the deterministic body parser, and is
best-effort (a failure never fails the draft). DB-backed; skips when the dev Postgres is
unreachable (conftest fixtures)."""
from __future__ import annotations

from app.models.agent_trace import AgentRun
from app.models.document import AcceptanceCriterion, ACStatus, DocumentRevision, SpecSection


class _Creds:
    api_key = "test-key"
    model = "claude-test"


# A drafted body the writer would produce: a Requirements bullet (NOT an AC) + an Acceptance
# Criteria section with the bold-inline `**AC-1** (verifies FR-1): …` form the writer emits.
_BODY = (
    "# Slack alerts\n\n"
    "## Requirements\n"
    "- **FR-1**: Post a message to a channel when a run fails.\n\n"
    "## Acceptance Criteria\n"
    "**AC-1** (verifies FR-1): Given a failed run, when it finishes, then a Slack message is posted.\n"
)

# A parsed LLM-extraction result whose source_span is a verbatim substring of _BODY (so
# persist_extraction's span-verification accepts it).
_LLM_PARSED = {"sections": [{
    "title": "Acceptance Criteria",
    "acceptance_criteria": [{
        "description": "A Slack message is posted when a run fails.",
        "category": "functional",
        "verification_method": "manual",
        "source_span": "Given a failed run, when it finishes, then a Slack message is posted.",
    }],
    "test_case_specs": [],
}]}


def _run_writer(db, owner, doc, monkeypatch):
    """Drive SpecWriterEngine.execute with a stubbed LLM draft; returns the RunOutcome."""
    from app.services import chunking, run_engine, run_stream
    from app.services import llm as llm_mod

    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, d: None)
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "stream_llm", lambda system, user, **kw: _BODY)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id,
                   engine_input={"document_id": str(doc.id), "prompt": "A Slack alert idea"})
    db.add(run); db.flush()
    return run_engine.resolve_engine("spec_writer").execute(db, run)


def _sections(db, doc):
    return db.query(SpecSection).filter(SpecSection.document_id == doc.id).all()


def _acs(db, doc):
    return (
        db.query(AcceptanceCriterion)
        .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
        .filter(SpecSection.document_id == doc.id)
        .all()
    )


def test_spec_writer_structures_sections(db, owner, make_spec_doc, monkeypatch):
    """AC-5: after a run, the doc has >=1 SpecSection and >=1 draft AC (preferred LLM branch)."""
    from app.services import spec_extraction

    doc = make_spec_doc()
    monkeypatch.setattr(spec_extraction, "extract_from_text", lambda *a, **k: _LLM_PARSED)

    outcome = _run_writer(db, owner, doc, monkeypatch)
    db.flush()

    assert outcome.status == "completed"
    assert len(_sections(db, doc)) >= 1
    acs = _acs(db, doc)
    assert len(acs) >= 1
    assert all(ac.status == ACStatus.not_met for ac in acs)


def test_spec_writer_falls_back_to_deterministic_parse(db, owner, make_spec_doc, monkeypatch):
    """When LLM extraction yields nothing, the deterministic body parser (with the #366 bold-inline
    regex) still structures the drafted body."""
    from app.services import spec_extraction

    doc = make_spec_doc()
    monkeypatch.setattr(spec_extraction, "extract_from_text", lambda *a, **k: None)

    outcome = _run_writer(db, owner, doc, monkeypatch)
    db.flush()

    assert outcome.status == "completed"
    # _BODY's "## Acceptance Criteria" + "**AC-1** …" line → one section, one AC via the parser.
    assert len(_sections(db, doc)) >= 1
    acs = _acs(db, doc)
    assert len(acs) >= 1
    assert all(ac.status == ACStatus.not_met for ac in acs)


def test_structuring_failure_is_best_effort(db, owner, make_spec_doc, monkeypatch):
    """AC-7: a structuring failure must not fail the draft — the run completes and the drafted
    revision is intact, just without sections (skipped, not partially applied)."""
    from app.services import spec_body_parse, spec_extraction

    doc = make_spec_doc()

    def _boom(*a, **k):
        raise RuntimeError("extraction exploded")

    monkeypatch.setattr(spec_extraction, "extract_from_text", _boom)
    monkeypatch.setattr(spec_body_parse, "parse_body_to_structure", _boom)  # fallback explodes too

    outcome = _run_writer(db, owner, doc, monkeypatch)
    db.flush()

    assert outcome.status == "completed"                    # draft still succeeds
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert rev.content_text == _BODY.strip()                # the drafted body is intact (writer strips)
    assert _sections(db, doc) == []                         # structuring skipped, not partial


def test_emitted_acs_are_draft(db, owner, make_spec_doc, monkeypatch):
    """AC-8: emitted ACs are not_met and the doc readiness is unchanged (agent never ratifies)."""
    from app.services import spec_extraction

    doc = make_spec_doc()
    readiness_before = doc.readiness
    monkeypatch.setattr(spec_extraction, "extract_from_text", lambda *a, **k: _LLM_PARSED)

    _run_writer(db, owner, doc, monkeypatch)
    db.flush()
    db.refresh(doc)

    assert _acs(db, doc), "expected at least one emitted AC"
    assert all(ac.status == ACStatus.not_met for ac in _acs(db, doc))
    assert doc.readiness == readiness_before                # readiness untouched (still draft)
