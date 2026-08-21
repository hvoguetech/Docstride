"""Async document ingestion (atlas #649): from-upload stores the original + creates a `parsing` doc +
enqueues; the worker task normalizes to markdown and flips status to ready/failed; 5MB cap + re-parse."""

from app.api import workspace_scoped as ws_api
from app.core.config import settings
from app.models.document import Document, DocumentRevision
from app.models.workspace import Workspace


def _ws(db, owner):
    ws = Workspace(name="Ingest WS", slug=f"ingest-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


def _upload(client, ws, filename, content, ctype="text/markdown"):
    return client.post(f"/api/v1/workspaces/{ws.slug}/documents/from-upload",
                       files={"file": (filename, content, ctype)})


def test_from_upload_creates_parsing_doc_and_enqueues(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    enq = {}
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id: enq.__setitem__("id", str(doc_id)))
    put = {}
    monkeypatch.setattr(ws_api.blob_store, "put_bytes",
                        lambda key, data, ct=None: (put.update(key=key, size=len(data)) or key))
    r = _upload(client, ws, "notes.md", b"# Notes\n\nbody")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "parsing"
    doc = db.query(Document).filter(Document.id == body["id"]).first()
    assert doc.source_file["status"] == "parsing"
    assert doc.source_file["blob_key"] == put["key"] and doc.source_file["name"] == "notes.md"
    assert doc.source_file["size"] == len(b"# Notes\n\nbody")
    assert enq["id"] == body["id"]                       # async parse enqueued, not run inline
    # Chat uploads land in a dedicated "Uploads" folder, not the library root (#650).
    from app.models.document import Folder
    assert doc.folder_id is not None
    assert db.query(Folder).filter(Folder.id == doc.folder_id).first().name == "Uploads"


def test_list_exposes_parse_status(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    _upload(client, ws, "n.md", b"# n")
    docs = client.get(f"/api/v1/workspaces/{ws.slug}/documents").json()["documents"]
    assert any(d.get("parse_status") == "parsing" for d in docs)   # library can badge in-flight docs


def test_from_upload_rejects_oversize(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(settings, "DOC_UPLOAD_MAX_BYTES", 8)
    assert _upload(client, ws, "big.md", b"way more than eight bytes").status_code == 413


def test_from_upload_unsupported_type(client, db, owner):
    ws = _ws(db, owner)
    assert _upload(client, ws, "pic.png", b"\x89PNG\r\n", "image/png").status_code == 415


def test_parse_status_reports_parsing(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    body = _upload(client, ws, "n.md", b"# n").json()
    s = client.get(f"/api/v1/workspaces/{ws.slug}/documents/{body['id']}/parse-status")
    assert s.status_code == 200 and s.json()["status"] == "parsing"


def test_reparse_requires_an_uploaded_original(client, db, owner):
    ws = _ws(db, owner)
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents",
                    json={"title": "Authored", "content_json": {"type": "doc", "content": []},
                          "content_text": "x", "content_html": ""})
    did = r.json()["id"]
    assert client.post(f"/api/v1/workspaces/{ws.slug}/documents/{did}/reparse").status_code == 409


def _make_parsing_doc(client, db, owner, monkeypatch, filename="spec.md"):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    body = _upload(client, ws, filename, b"placeholder").json()
    return ws, body["id"]


def test_parse_document_task_publishes_markdown(client, db, owner, monkeypatch):
    ws, did = _make_parsing_doc(client, db, owner, monkeypatch)
    from app.services import object_store, chunking
    from app.tasks import doc_parse_tasks
    monkeypatch.setattr(object_store.blob_store, "get_bytes", lambda key: b"# Parsed Title\n\nreal body")
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, _doc: None)
    monkeypatch.setattr(chunking, "run_embed_for_document", lambda _id: None)

    out = doc_parse_tasks._parse_document(db, did)
    assert out["status"] == "ready"
    doc = db.query(Document).filter(Document.id == did).first()
    assert doc.source_file["status"] == "ready" and doc.source_file.get("error") is None
    assert doc.title == "Parsed Title"
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert rev.content_text.startswith("# Parsed Title")


def test_parse_document_task_marks_failed_on_empty(client, db, owner, monkeypatch):
    ws, did = _make_parsing_doc(client, db, owner, monkeypatch)
    from app.services import object_store
    from app.tasks import doc_parse_tasks
    monkeypatch.setattr(object_store.blob_store, "get_bytes", lambda key: b"")   # empty → DocImportError
    out = doc_parse_tasks._parse_document(db, did)
    assert out["status"] == "failed"
    doc = db.query(Document).filter(Document.id == did).first()
    assert doc.source_file["status"] == "failed" and doc.source_file["error"]


# ── AI parser: workspace default (B) + per-doc override (A) (#652) ─────────────

def _pdf_doc(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id, parser=None: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    did = _upload(client, ws, "spec.pdf", b"%PDF placeholder", "application/pdf").json()["id"]
    return ws, did


def test_reparse_parser_override_validation(client, db, owner, monkeypatch):
    ws, did = _pdf_doc(client, db, owner, monkeypatch)
    enq = {}
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id, parser=None: enq.update(parser=parser))
    assert client.post(f"/api/v1/workspaces/{ws.slug}/documents/{did}/reparse?parser=nope").status_code == 422
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents/{did}/reparse?parser=ai")
    assert r.status_code == 202 and enq["parser"] == "ai"     # per-doc override reaches the task


def test_workspace_default_ai_routes_to_llm_parser(client, db, owner, monkeypatch):
    ws, did = _pdf_doc(client, db, owner, monkeypatch)
    ws.doc_parser = "ai"; db.flush()                          # workspace default = AI
    from app.services import object_store, chunking, llm_doc_parse
    from app.tasks import doc_parse_tasks
    monkeypatch.setattr(object_store.blob_store, "get_bytes", lambda key: b"%PDF real")
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, _doc: None)
    monkeypatch.setattr(chunking, "run_embed_for_document", lambda _id: None)
    monkeypatch.setattr(llm_doc_parse, "parse_pdf_to_markdown",
                        lambda db, ws_id, content, name: ("AI Title", "# AI Title\n\n```py\nx = 1\n```"))
    out = doc_parse_tasks._parse_document(db, did)            # no override → workspace default 'ai'
    assert out["status"] == "ready" and out["parser"] == "ai"
    doc = db.query(Document).filter(Document.id == did).first()
    assert doc.source_file["parser"] == "ai"
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "```py" in rev.content_text                        # code preserved as a fenced block


def test_ai_parse_falls_back_to_docling_on_error(client, db, owner, monkeypatch):
    ws, did = _pdf_doc(client, db, owner, monkeypatch)
    ws.doc_parser = "ai"; db.flush()
    from app.services import object_store, chunking, llm_doc_parse, doc_import
    from app.tasks import doc_parse_tasks
    monkeypatch.setattr(object_store.blob_store, "get_bytes", lambda key: b"%PDF")
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, _doc: None)
    monkeypatch.setattr(chunking, "run_embed_for_document", lambda _id: None)

    def _boom(*a, **k):
        raise llm_doc_parse.DocParseError("no key")
    monkeypatch.setattr(llm_doc_parse, "parse_pdf_to_markdown", _boom)
    monkeypatch.setattr(doc_import, "parse_to_markdown", lambda name, content, mime=None: ("Fallback", "docling md"))
    out = doc_parse_tasks._parse_document(db, did)
    assert out["status"] == "ready" and out["parser"] == "docling"   # AI failed → Docling, not a hard failure


def test_workspace_update_sets_doc_parser(client, db, owner):
    ws = _ws(db, owner)
    r = client.patch(f"/api/v1/workspaces/{ws.slug}", json={"doc_parser": "ai"})
    assert r.status_code == 200, r.text
    assert r.json()["doc_parser"] == "ai"
    assert client.patch(f"/api/v1/workspaces/{ws.slug}", json={"doc_parser": "nope"}).status_code == 422
