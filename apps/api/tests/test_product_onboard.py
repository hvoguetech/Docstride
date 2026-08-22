"""Product onboarding reuses the doc pipeline (atlas #654): from-upload can home a doc onto a product,
and onboard concatenates several docs + pasted text into the model-draft input."""

from app.api import workspace_scoped as ws_api
from app.models.workspace import Workspace
from app.models.product import Product
from app.models.document import Document, DocumentRevision, Folder


def _ws(db, owner):
    ws = Workspace(name="P WS", slug=f"p-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


def _product(db, ws, owner):
    p = Product(workspace_id=ws.id, name="Acme", slug="acme", created_by=owner.id)
    db.add(p); db.flush()
    return p


def _doc(db, ws, owner, title, text):
    d = Document(workspace_id=ws.id, title=title, author_id=owner.id)
    db.add(d); db.flush()
    r = DocumentRevision(document_id=d.id, revision_number=1, editor_id=owner.id, title=title,
                         content_json={"type": "doc"}, content_html="", content_text=text)
    db.add(r); db.flush()
    d.current_revision_id = r.id; db.flush()
    return d


def test_from_upload_homes_onto_product(client, db, owner, monkeypatch):
    ws = _ws(db, owner); p = _product(db, ws, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id, parser=None: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents/from-upload",
                    files={"file": ("spec.md", b"# x", "text/markdown")},
                    data={"product_id": str(p.id)})
    assert r.status_code == 201, r.text
    doc = db.query(Document).filter(Document.id == r.json()["id"]).first()
    assert str(doc.product_id) == str(p.id)          # upload homed onto the product


# ── product folder + name uniqueness (atlas #662) ───────────────────────────────

def test_create_product_creates_named_folder(client, db, owner):
    ws = _ws(db, owner)
    r = client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "Orders Platform"})
    assert r.status_code == 201, r.text
    fid = r.json()["folder_id"]
    assert fid                                              # response carries the folder id
    f = db.query(Folder).filter(Folder.id == fid).first()
    assert f is not None and f.name == "Orders Platform"   # a workspace-root folder named after the product
    assert f.workspace_id == ws.id and f.parent_id is None


def test_product_name_unique_in_workspace(client, db, owner):
    ws = _ws(db, owner)
    assert client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "Orders"}).status_code == 201
    r = client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "orders"})   # case-insensitive
    assert r.status_code == 409, r.text


def test_from_upload_lands_in_product_folder(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "_enqueue_parse", lambda doc_id, parser=None: None)
    monkeypatch.setattr(ws_api.blob_store, "put_bytes", lambda k, d, ct=None: k)
    pr = client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "Widgets"}).json()
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents/from-upload",
                    files={"file": ("spec.md", b"# x", "text/markdown")},
                    data={"product_id": pr["id"]})
    assert r.status_code == 201, r.text
    doc = db.query(Document).filter(Document.id == r.json()["id"]).first()
    assert str(doc.folder_id) == str(pr["folder_id"])      # landed in the product's folder, not "Uploads"
    assert str(doc.product_id) == pr["id"]


def test_create_product_scaffolds_docs_skeleton(client, db, owner):
    ws = _ws(db, owner)
    pr = client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "Zeta"}).json()
    root_id = pr["folder_id"]
    # the /docs subtree is created under the product root
    docs = db.query(Folder).filter(Folder.workspace_id == ws.id, Folder.parent_id == root_id,
                                   Folder.name == "docs").first()
    assert docs is not None
    product_sub = db.query(Folder).filter(Folder.parent_id == docs.id, Folder.name == "product").first()
    assert product_sub is not None
    # empty homes for code apps + skills exist too
    names = {f.name for f in db.query(Folder).filter(Folder.parent_id == root_id).all()}
    assert {"docs", ".claude", "backend", "frontend", "mobile"} <= names
    # seed docs are created and homed on the product
    titles = {d.title for d in db.query(Document).filter(Document.product_id == pr["id"]).all()}
    assert {"CLAUDE.md", "AGENTS.md", "README.md", "overview.md", "standards.md"} <= titles
    overview = db.query(Document).filter(Document.folder_id == product_sub.id,
                                         Document.title == "overview.md").first()
    assert overview is not None and overview.current_revision_id is not None


def test_rename_product_renames_its_folder(client, db, owner):
    ws = _ws(db, owner)
    pr = client.post(f"/api/v1/workspaces/{ws.slug}/products", json={"name": "Alpha"}).json()
    up = client.patch(f"/api/v1/workspaces/{ws.slug}/products/{pr['id']}", json={"name": "Beta"})
    assert up.status_code == 200, up.text
    f = db.query(Folder).filter(Folder.id == pr["folder_id"]).first()
    assert f is not None and f.name == "Beta"              # folder tracks the rename


def test_onboard_concatenates_docs_and_text(client, db, owner, monkeypatch):
    ws = _ws(db, owner); p = _product(db, ws, owner)
    d1 = _doc(db, ws, owner, "README", "readme body")
    d2 = _doc(db, ws, owner, "PRD", "prd body")
    from app.services import product_onboard
    seen = {}
    monkeypatch.setattr(product_onboard, "draft_model",
                        lambda _db, _product, source, business_context=None: (seen.update(source=source) or {"identity": {"name": "Acme"}}))
    r = client.post(f"/api/v1/workspaces/{ws.slug}/products/{p.id}/onboard",
                    json={"text": "pasted note", "document_ids": [str(d1.id), str(d2.id)]})
    assert r.status_code == 200, r.text
    src = seen["source"]
    assert "pasted note" in src and "readme body" in src and "prd body" in src   # all sources fed
    assert "# README" in src and "# PRD" in src                                   # titled per doc
