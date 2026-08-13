"""Spec Studio — dashboard generate/upload endpoints + the SpecWriterEngine (atlas #259).

Endpoint tests spy the dispatch (execute_agent_run.delay) so the request path is exercised
without running a worker/model; the launched run is asserted on the persisted AgentRun. The
engine test patches the LLM boundary so drafting is deterministic/offline.
"""

from __future__ import annotations

import pytest

from app.models.agent_trace import AgentRun
from app.models.document import Document, DocumentRevision


@pytest.fixture()
def spy_dispatch(monkeypatch):
    """Spy execute_agent_run.delay so launched runs are recorded, not executed."""
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay", lambda *a, **k: calls.append((a, k)))
    return calls


# ── endpoints ──────────────────────────────────────────────────────────────────

def test_generate_launches_spec_writer_run(client, db, owner, repo, spy_dispatch):
    r = client.post("/api/v1/studio/specs/generate",
                    json={"owner": owner.username, "repo": repo.name,
                          "prompt": "A Slack alert when a run fails"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stream_url"] == f"/api/v1/runs/{body['run_id']}/stream"
    assert body["spec_url"] == f"/{owner.username}/{repo.name}/docs/{body['document_id']}"

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run.runtime == "spec_writer" and run.agent_name == "spec-writer"
    assert run.repository_id == repo.id
    assert run.engine_input["prompt"] == "A Slack alert when a run fails"
    assert run.engine_input["document_id"] == body["document_id"]

    # A (currently empty) spec doc was created to host the draft.
    doc = db.query(Document).filter(Document.id == body["document_id"]).first()
    assert doc is not None and doc.repository_id == repo.id

    assert spy_dispatch == [((body["run_id"],), {})]   # thin dispatch = run_id only


def test_upload_launches_spec_planner_run(client, db, owner, repo, spy_dispatch):
    r = client.post(
        "/api/v1/studio/specs/upload",
        data={"owner": owner.username, "repo": repo.name},
        files={"file": ("idea.md", b"# Alerting\n\nPost alerts to Slack.", "text/markdown")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run.runtime == "spec_planner" and run.agent_name == "spec-planner"
    assert run.engine_input["document_id"] == body["document_id"]

    # The uploaded content became the spec doc's content.
    doc = db.query(Document).filter(Document.id == body["document_id"]).first()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "Post alerts to Slack" in (rev.content_text or "")
    assert spy_dispatch == [((body["run_id"],), {})]


def test_generate_unknown_repo_404(client, owner, spy_dispatch):
    r = client.post("/api/v1/studio/specs/generate",
                    json={"owner": owner.username, "repo": "no-such-repo", "prompt": "x"})
    assert r.status_code == 404
    assert not spy_dispatch


def test_generate_applies_selected_category(client, db, owner, repo, spy_dispatch):
    """The "kind of spec" (document category) flows through to the created doc — which is what
    spec_writer keys off to pick the structure template."""
    r = client.post("/api/v1/studio/specs/generate",
                    json={"owner": owner.username, "repo": repo.name,
                          "prompt": "An API spec", "category": "product-spec"})
    assert r.status_code == 200, r.text
    doc = db.query(Document).filter(Document.id == r.json()["document_id"]).first()
    assert doc is not None
    assert getattr(doc.category, "slug", None) == "product-spec"


def test_generate_rejects_unknown_category(client, owner, repo, spy_dispatch):
    """Guards the pass-through: an unknown category slug reaches document category resolution (which
    rejects it) rather than being silently ignored — i.e. the field is honored, not hardcoded."""
    r = client.post("/api/v1/studio/specs/generate",
                    json={"owner": owner.username, "repo": repo.name,
                          "prompt": "x", "category": "not-a-real-category-xyz"})
    assert r.status_code >= 400
    assert not spy_dispatch


def test_generate_links_and_passes_reference_docs(client, db, owner, repo, make_spec_doc, spy_dispatch):
    """Attached reference docs are linked to the new spec (backlink graph) and their ids are handed
    to spec_writer (which folds their content into the drafting prompt)."""
    ref = make_spec_doc()
    r = client.post("/api/v1/studio/specs/generate",
                    json={"owner": owner.username, "repo": repo.name,
                          "prompt": "Build on the existing spec",
                          "reference_document_ids": [str(ref.id)]})
    assert r.status_code == 200, r.text
    body = r.json()

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run.engine_input["reference_document_ids"] == [str(ref.id)]

    from app.models.reference import document_reference_table
    link = db.execute(document_reference_table.select().where(
        document_reference_table.c.referenced_document_id == ref.id)).first()
    assert link is not None  # the new spec references the attached doc


def test_generate_workspace_spec_is_repo_less(client, db, support_ws, spy_dispatch):
    """Phase 2 (atlas #401): a workspace-level spec is born with NO project — repository_id NULL,
    workspace_id set — and its spec_writer run is likewise repo-less + workspace-scoped."""
    r = client.post(f"/api/v1/studio/workspaces/{support_ws.slug}/specs/generate",
                    json={"prompt": "A cross-project standards doc", "title": "Standards"})
    assert r.status_code == 200, r.text
    body = r.json()

    doc = db.query(Document).filter(Document.id == body["document_id"]).first()
    assert doc is not None and doc.repository_id is None
    assert str(doc.workspace_id) == str(support_ws.id)
    assert getattr(doc.category, "slug", None) == "product-spec"   # category still resolved

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run.runtime == "spec_writer" and run.repository_id is None
    assert str(run.workspace_id) == str(support_ws.id)
    assert spy_dispatch == [((body["run_id"],), {})]


def test_generate_workspace_spec_unknown_workspace_404(client, spy_dispatch):
    r = client.post("/api/v1/studio/workspaces/no-such-ws/specs/generate", json={"prompt": "x"})
    assert r.status_code == 404
    assert not spy_dispatch


def test_workspace_specs_lists_the_repo_less_spec(client, db, support_ws, spy_dispatch):
    """A workspace-level spec born via generate appears in GET /workspaces/{slug}/specs (Phase 2)."""
    gen = client.post(f"/api/v1/studio/workspaces/{support_ws.slug}/specs/generate",
                      json={"prompt": "A cross-project standards doc", "title": "Standards"})
    assert gen.status_code == 200, gen.text
    doc_id = gen.json()["document_id"]

    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/specs")
    assert r.status_code == 200, r.text
    rows = r.json()
    row = next((x for x in rows if x["id"] == doc_id), None)
    assert row is not None, "the workspace spec should be listed"
    assert row["title"] == "Standards" and row["category_slug"] == "product-spec"

    # ...and it is openable via the workspace-scoped document GET (Phase 2b).
    d = client.get(f"/api/v1/workspaces/{support_ws.slug}/documents/{doc_id}")
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["id"] == doc_id and body["title"] == "Standards"


def test_workspace_document_404_for_unknown_doc(client, support_ws):
    import uuid
    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/documents/{uuid.uuid4()}")
    assert r.status_code == 404


def test_route_workspace_spec_binds_to_project(client, db, support_ws, owner, spy_dispatch):
    """Phase 3 (atlas #401): routing a repo-less workspace spec to a project in the SAME workspace
    sets repository_id — the spec leaves the workspace's unassigned list and joins the project."""
    from app.models.repository import Repository, RepositoryVisibility
    proj = Repository(owner_id=owner.id, name="home-proj",
                      visibility=RepositoryVisibility.PRIVATE, workspace_id=support_ws.id)
    db.add(proj)
    db.flush()

    gen = client.post(f"/api/v1/studio/workspaces/{support_ws.slug}/specs/generate",
                      json={"prompt": "A roadmap", "title": "Roadmap"})
    doc_id = gen.json()["document_id"]

    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/{doc_id}/route",
                    json={"owner": owner.username, "repo": "home-proj"})
    assert r.status_code == 200, r.text
    assert r.json()["spec_url"] == f"/{owner.username}/home-proj/docs/{doc_id}"

    doc = db.query(Document).filter(Document.id == doc_id).first()
    assert str(doc.repository_id) == str(proj.id)   # bound to the project
    # ...and it's no longer an unassigned workspace spec.
    lst = client.get(f"/api/v1/workspaces/{support_ws.slug}/specs").json()
    assert all(row["id"] != doc_id for row in lst)


def test_route_rejects_project_in_another_workspace(client, db, support_ws, owner, repo, spy_dispatch):
    """The target project must live in the same workspace — a foreign project is a 400, and the
    doc stays repo-less."""
    gen = client.post(f"/api/v1/studio/workspaces/{support_ws.slug}/specs/generate",
                      json={"prompt": "x", "title": "Roadmap"})
    doc_id = gen.json()["document_id"]
    # `repo` fixture has no workspace_id → not in support_ws.
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/{doc_id}/route",
                    json={"owner": owner.username, "repo": repo.name})
    assert r.status_code == 400, r.text
    doc = db.query(Document).filter(Document.id == doc_id).first()
    assert doc.repository_id is None


def test_intent_no_active_spec_is_generate(client, owner, repo):
    """No spec open → nothing to refine, so a message drafts a new spec (no LLM needed)."""
    r = client.post("/api/v1/studio/intent",
                    json={"owner": owner.username, "repo": repo.name, "prompt": "A new billing system"})
    assert r.status_code == 200, r.text
    assert r.json()["intent"] == "generate"


def test_intent_active_spec_llm_routes(client, db, owner, repo, make_spec_doc, monkeypatch):
    """With a spec open, the LLM judge decides refine vs. new-spec; we assert both routings."""
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    class _Creds:
        api_key = "k"
        model = "m"
    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository", lambda *a, **k: _Creds())
    doc = make_spec_doc()
    url = "/api/v1/studio/intent"
    payload = {"owner": owner.username, "repo": repo.name, "prompt": "add rate limiting", "document_id": str(doc.id)}

    # classify() parses the model's JSON reply; mock call_llm accordingly.
    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: '{"intent": "generate", "confidence": 0.9}')
    assert client.post(url, json=payload).json()["intent"] == "generate"

    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: '{"intent": "refine", "confidence": 0.9}')
    assert client.post(url, json=payload).json()["intent"] == "refine"

    # A plain "build the code" request routes to build (execution), not a spec edit.
    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: '{"intent": "build", "confidence": 0.9}')
    assert client.post(url, json=payload).json()["intent"] == "build"

    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: "not json")   # unparseable → fallback
    assert client.post(url, json=payload).json()["intent"] == "unsure"

    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: None)   # LLM unavailable → ask the user
    assert client.post(url, json=payload).json()["intent"] == "unsure"


def test_intent_empty_prompt_400(client, owner, repo):
    r = client.post("/api/v1/studio/intent",
                    json={"owner": owner.username, "repo": repo.name, "prompt": "  "})
    assert r.status_code == 400


def test_refine_with_instruction_skips_question_gate(client, db, owner, repo, make_spec_doc, spy_dispatch):
    """Freeform refine: a free-text instruction refines the spec with no clarifying questions, and
    the prompt carries the ID-preservation directive."""
    doc = make_spec_doc()
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/refine",
        json={"instruction": "Add rate limiting to FR-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run.runtime == "spec_writer" and run.engine_input.get("mode") == "refine"
    assert "Add rate limiting to FR-1" in run.engine_input["prompt"]
    assert "PRESERVE every existing stable identifier" in run.engine_input["prompt"]
    assert spy_dispatch == [((body["run_id"],), {})]


def test_refine_without_instruction_or_questions_400(client, db, owner, repo, make_spec_doc, spy_dispatch):
    """No instruction and no answered questions → refine is refused (nothing to fold in)."""
    doc = make_spec_doc()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/refine", json={})
    assert r.status_code == 400
    assert not spy_dispatch


def test_refine_scopes_and_passes_reference_docs(client, db, owner, repo, make_spec_doc, spy_dispatch):
    """Refine threads same-project reference docs to the writer (authoritative context) and drops any
    id that isn't a document in THIS project (no cross-repo content)."""
    import uuid
    doc = make_spec_doc()
    ref = make_spec_doc()
    foreign = str(uuid.uuid4())  # not a doc in this repo → must be filtered out
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/refine",
        json={"instruction": "Fold in the referenced doc",
              "reference_document_ids": [str(ref.id), foreign]})
    assert r.status_code == 200, r.text
    run = db.query(AgentRun).filter(AgentRun.id == r.json()["run_id"]).first()
    assert run.engine_input["reference_document_ids"] == [str(ref.id)]  # foreign id scoped out


# ── SpecWriterEngine ─────────────────────────────────────────────────────────────

class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_spec_writer_drafts_and_writes_revision(db, owner, make_spec_doc, monkeypatch):
    from app.services import chunking, run_engine, run_stream, spec_writer
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, d: None)

    frames = []
    monkeypatch.setattr(run_stream, "publish", lambda run_id, payload, **k: frames.append(payload))

    def fake_stream(system, user, *, model=None, api_key=None, on_delta=None, **kw):
        assert "Slack" in user                      # the prompt is fed to the writer
        on_delta("thinking", "outline… ")
        on_delta("text", "# Slack alerts\n")
        on_delta("text", "Post to a channel.")
        return "# Slack alerts\nPost to a channel."
    monkeypatch.setattr(llm_mod, "stream_llm", fake_stream)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id,
                   engine_input={"document_id": str(doc.id), "prompt": "A Slack alert idea"})
    db.add(run); db.flush()

    outcome = run_engine.resolve_engine("spec_writer").execute(db, run)
    assert outcome.status == "completed"

    db.refresh(doc)
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert rev.content_text == "# Slack alerts\nPost to a channel."
    assert rev.content_json.get("format") == "markdown"
    kinds = [f.get("type") for f in frames]
    assert "thinking_delta" in kinds and "text_delta" in kinds


def test_spec_writer_without_document_fails_soft(db):
    from app.services import run_engine
    run = AgentRun(status="running", runtime="spec_writer", engine_input={"prompt": "x"})
    db.add(run); db.flush()
    outcome = run_engine.resolve_engine("spec_writer").execute(db, run)
    assert outcome.status == "failed" and "document_id" in outcome.outcome


def test_spec_writer_without_key_fails_soft(db, make_spec_doc, monkeypatch):
    from app.services import run_engine
    doc = make_spec_doc()
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: type("C", (), {"api_key": None, "model": None})())
    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   engine_input={"document_id": str(doc.id), "prompt": "idea"})
    db.add(run); db.flush()
    outcome = run_engine.resolve_engine("spec_writer").execute(db, run)
    assert outcome.status == "failed" and "isn't configured" in outcome.outcome
