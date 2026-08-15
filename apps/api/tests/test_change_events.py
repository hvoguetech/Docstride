"""SpecOps ChangeEvent impact-analysis parsing (atlas #608) — the fragile bits (JSON extraction +
normalization) unit-tested without a DB/LLM. End-to-end (create → analyze → impact) is verified live.

The change loop's ``propose`` now drafts via the SHARED refine engine, so an external ``refine`` agent
override backs the Changes surface too — that orchestration is covered here with a stubbed dispatch."""
from app.services import impact_analysis as ia


def test_orm_mappers_configure():
    """Guard against the #609 regression: ChangeEvent has two FKs to documents (document_id +
    source_document_id), so the `document` relationship MUST name foreign_keys — else
    configure_mappers() raises AmbiguousForeignKeysError and every ORM query fails app-wide.
    `import app.main` does NOT catch this (mapper config is lazy); configure_mappers() does."""
    import app.main  # noqa: F401 — register all models
    from sqlalchemy.orm import configure_mappers
    configure_mappers()


def test_extract_json_from_fenced_or_noisy():
    assert ia._extract_json('```json\n{"a":1}\n```') == '{"a":1}'
    assert ia._extract_json('Sure! {"affected":[]} done') == '{"affected":[]}'
    assert ia._extract_json('{"x":{"y":2}}') == '{"x":{"y":2}}'


def test_normalize_clamps_and_defaults():
    out = ia._normalize([
        {"target_type": "ac", "target_id": "abc", "target_ref": "AC-3", "severity": "HIGH", "rationale": "r"},
        {"target_type": "weird", "target_id": 7, "severity": "urgent"},   # bad type + bad severity
        "not a dict",
    ])
    assert len(out) == 2
    assert out[0] == {"target_type": "ac", "target_id": "abc", "target_ref": "AC-3", "severity": "high", "rationale": "r"}
    # bad target_type → 'ac'; non-string id → str; missing/invalid severity → 'medium'
    assert out[1]["target_type"] == "ac"
    assert out[1]["target_id"] == "7"
    assert out[1]["severity"] == "medium"


def test_normalize_non_list():
    assert ia._normalize(None) == []
    assert ia._normalize({"affected": 1}) == []


# ── change loop orchestrates over the shared refine engine (external override backs Changes too) ──

def _spec_with_sections(db, doc, owner):
    """Give ``doc`` a current revision + SpecSection rows for a two-section spec."""
    from app.models.document import DocumentRevision, SpecSection
    body = "## Goals\n\nG-1 ship it.\n\n## Requirements\n\nFR-1 must log in.\n"
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = body
    for i, title in enumerate(("Goals", "Requirements")):
        db.add(SpecSection(document_id=doc.id, title=title, content="x", position=i))
    db.flush()
    return body


def test_propose_routes_through_external_refine_override(db, owner, repo, support_ws,
                                                         make_spec_doc, monkeypatch):
    """A bound external `refine` command drafts the change proposal — proving Changes reuses the same
    engine as /refine (no parallel prompt), and the refined body becomes per-section edits to apply."""
    from app.models.change_event import ChangeEvent
    from app.models.command import Command, CommandBinding
    from app.services import change_loop, command_dispatch

    repo.workspace_id = support_ws.id
    db.flush()
    doc = make_spec_doc()
    _spec_with_sections(db, doc, owner)

    cmd = Command(workspace_id=support_ws.id, slug="ext-refine", title="ext", delivery_mode="push",
                  endpoint_url="https://crew.example/refine")
    db.add(cmd); db.flush()
    db.add(CommandBinding(workspace_id=support_ws.id, repository_id=repo.id, capability="refine",
                          command_id=cmd.id, enabled=True))
    db.flush()

    ce = ChangeEvent(workspace_id=support_ws.id, document_id=doc.id, title="tighten login",
                     source="Security review", source_material="MFA is now required.",
                     status="analyzed", created_by=owner.id,
                     impact={"affected": [{"target_ref": "FR-1", "severity": "high",
                                           "rationale": "login flow changes"}]})
    db.add(ce); db.flush()

    # The external agent revises ONLY the Requirements section; the engine's output is authoritative.
    revised = "## Goals\n\nG-1 ship it.\n\n## Requirements\n\nFR-1 must log in with MFA.\n"

    class _Resp:
        status_code = 200
        text = ""
        def json(self):
            return {"content": revised, "summary": "require MFA at login"}

    monkeypatch.setattr(command_dispatch.httpx, "post", lambda *a, **k: _Resp())

    proposal = change_loop.propose(db, ce)

    assert proposal["source"] == "command_override"
    assert proposal["command"] == "ext-refine"
    assert proposal["summary"] == "require MFA at login"
    assert proposal["revised_body"].strip() == revised.strip()
    # Only the changed section surfaces as an edit; Goals is untouched.
    titles = {e["section_title"] for e in proposal["edits"]}
    assert titles == {"Requirements"}
    assert "MFA" in proposal["edits"][0]["new_content"]

    # apply() splices that edit in place → new revision body carries the change, Goals preserved.
    from app.models.document import DocumentRevision, Document as _Doc
    result = change_loop.apply(db, ce, owner)
    assert result["status"] == "applied" and result["decision_id"]
    doc2 = db.query(_Doc).filter(_Doc.id == doc.id).first()
    new_rev = (db.query(DocumentRevision)
               .filter(DocumentRevision.id == doc2.current_revision_id).first())
    assert "FR-1 must log in with MFA." in new_rev.content_text
    assert "G-1 ship it." in new_rev.content_text
    assert ce.status == "applied"
