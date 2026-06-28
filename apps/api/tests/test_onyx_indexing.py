"""Per-workspace Onyx project + document/spec indexing."""

import pytest

from app.core.config import settings
from app.models.document import Document, DocumentRevision, ContextType, ContextStatus
from app.services import onyx
from app.services import onyx_indexing as idx


@pytest.fixture()
def onyx_on(monkeypatch):
    monkeypatch.setattr(settings, "ONYX_API_KEY", "onyx_test_key")
    monkeypatch.setattr(settings, "ONYX_ENABLED", True)


@pytest.fixture()
def capture_post(monkeypatch):
    calls = []
    monkeypatch.setattr(onyx, "_post", lambda path, payload: calls.append((path, payload)) or {})
    return calls


def _doc(db, *, workspace_id=None, repository_id=None, owner, title="Arch",
         text="architecture notes", ctype=ContextType.durable_knowledge,
         cstatus=ContextStatus.active):
    doc = Document(workspace_id=workspace_id, repository_id=repository_id,
                   title=title, author_id=owner.id, context_type=ctype, context_status=cstatus)
    db.add(doc)
    db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id,
                           title=title, content_json={}, content_html=f"<p>{text}</p>",
                           content_text=text)
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


# --- service primitives ---

def test_project_name_is_workspace_name(support_ws):
    assert onyx.workspace_project_name(support_ws) == support_ws.name


def test_index_document_tags_workspace_project(support_ws, onyx_on, capture_post):
    ok = onyx.index_document(support_ws, doc_id="doc-1", title="t", text="body")
    assert ok is True
    path, payload = capture_post[0]
    assert path.endswith("/ingestion")
    assert payload["document_set"] == support_ws.name
    assert payload["document"]["metadata"]["workspace"] == support_ws.name
    assert payload["document"]["metadata"]["kind"] == "document"


def test_ensure_project_gated(monkeypatch, support_ws):
    monkeypatch.setattr(settings, "ONYX_API_KEY", None)
    assert onyx.ensure_project("WS") is False


def test_ensure_project_posts_when_enabled(onyx_on, capture_post):
    assert onyx.ensure_project("Acme WS", description="d") is True
    assert any(path.endswith("/document-set") for path, _ in capture_post)


# --- orchestration ---

def test_index_workspace_indexes_active_docs(db, support_ws, owner, onyx_on, capture_post):
    _doc(db, workspace_id=support_ws.id, owner=owner, title="Arch", text="how it works")
    res = idx.index_workspace(db, support_ws.id)
    assert res["enabled"] is True
    assert res["indexed"] == 1 and res["total"] == 1
    # project ensured + one ingestion, both scoped to the workspace name
    assert any(p.endswith("/document-set") for p, _ in capture_post)
    ingest = [pl for p, pl in capture_post if p.endswith("/ingestion")]
    assert ingest and ingest[0]["document_set"] == support_ws.name


def test_index_workspace_skips_transcript_and_deprecated(db, support_ws, owner, onyx_on, capture_post):
    _doc(db, workspace_id=support_ws.id, owner=owner, ctype=ContextType.transcript)
    _doc(db, workspace_id=support_ws.id, owner=owner, cstatus=ContextStatus.deprecated)
    res = idx.index_workspace(db, support_ws.id)
    assert res["total"] == 2 and res["indexed"] == 0 and res["skipped"] == 2


def test_index_workspace_includes_repo_docs(db, support_ws, owner, repo, onyx_on, capture_post):
    repo.workspace_id = support_ws.id
    db.flush()
    _doc(db, repository_id=repo.id, owner=owner, title="Repo doc", text="repo content")
    res = idx.index_workspace(db, support_ws.id)
    assert res["indexed"] == 1


def test_index_one_resolves_workspace_via_repo(db, support_ws, owner, repo, onyx_on, capture_post):
    repo.workspace_id = support_ws.id
    db.flush()
    doc = _doc(db, repository_id=repo.id, owner=owner, text="x")
    res = idx.index_one(db, doc.id)
    assert res["indexed"] is True and res["workspace"] == support_ws.slug


def test_index_one_skips_when_no_content(db, support_ws, owner, onyx_on, capture_post):
    doc = Document(workspace_id=support_ws.id, title="empty", author_id=owner.id)
    db.add(doc)
    db.flush()
    res = idx.index_one(db, doc.id)
    assert res.get("skipped") is True


# --- endpoint ---

def test_reindex_endpoint_disabled(client, support_ws):
    resp = client.post(f"/api/v1/workspaces/{support_ws.slug}/onyx/reindex")
    assert resp.status_code == 400


def test_reindex_endpoint_runs(client, db, support_ws, owner, onyx_on, capture_post):
    _doc(db, workspace_id=support_ws.id, owner=owner, text="content")
    resp = client.post(f"/api/v1/workspaces/{support_ws.slug}/onyx/reindex")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["project"] == support_ws.name and body["indexed"] == 1
