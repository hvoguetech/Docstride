"""PDF annotations (DMS content-capture): overlay CRUD + burn-in export.

Annotations are stored separately from the PDF; export flattens them into a NEW pdf, leaving the
page count (and the original) intact."""

import io
import uuid


def _make_pdf(pages: int = 2) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    for i in range(pages):
        c.drawString(72, 720, f"Page {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _make_pdf_asset(db, repo, owner, pages: int = 2):
    from app.models.file import FileAsset, FileVersion
    from app.services.object_store import blob_store, make_key
    data = _make_pdf(pages)
    key = make_key(f"files/{repo.id}/{uuid.uuid4()}", "doc.pdf")
    blob_store.put_bytes(key, data, "application/pdf")
    asset = FileAsset(repository_id=repo.id, name="doc.pdf", uploader_id=owner.id)
    db.add(asset); db.flush()
    ver = FileVersion(file_asset_id=asset.id, version_number=1, storage_key=key,
                      mime_type="application/pdf", size_bytes=len(data),
                      checksum="0" * 64, uploader_id=owner.id)
    db.add(ver); db.flush()
    asset.current_version_id = ver.id
    db.flush()
    return asset


def _base(owner, repo, asset):
    return f"/api/v1/repos/{owner.username}/{repo.name}/folders/files/{asset.id}/annotations"


def test_annotation_crud(client, owner, repo, db):
    asset = _make_pdf_asset(db, repo, owner)
    base = _base(owner, repo, asset)

    r = client.post(base, json={"page": 0, "type": "highlight", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.05, "color": "#f6c343"})
    assert r.status_code == 201 and r.json()["type"] == "highlight"
    ann_id = r.json()["id"]

    r = client.post(base, json={"page": 1, "type": "note", "x": 0.2, "y": 0.2, "body": "check this"})
    assert r.status_code == 201

    assert len(client.get(base).json()["annotations"]) == 2

    # Move the first annotation; out-of-range coords clamp to [0,1].
    r = client.patch(f"{base}/{ann_id}", json={"x": 1.5, "body": "moved"})
    assert r.status_code == 200 and r.json()["x"] == 1.0 and r.json()["body"] == "moved"

    assert client.delete(f"{base}/{ann_id}").status_code == 204
    assert len(client.get(base).json()["annotations"]) == 1


def test_bad_type_rejected(client, owner, repo, db):
    asset = _make_pdf_asset(db, repo, owner)
    base = _base(owner, repo, asset)
    assert client.post(base, json={"page": 0, "type": "scribble"}).status_code == 422


def test_export_flattens_and_preserves_pages(client, owner, repo, db):
    from pypdf import PdfReader
    asset = _make_pdf_asset(db, repo, owner, pages=2)
    base = _base(owner, repo, asset)
    client.post(base, json={"page": 0, "type": "highlight", "x": 0.1, "y": 0.1, "w": 0.4, "h": 0.05})
    client.post(base, json={"page": 1, "type": "note", "x": 0.2, "y": 0.2, "body": "a note that will be burned in"})

    r = client.get(f"{base}/export")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:4] == b"%PDF"
    out = PdfReader(io.BytesIO(r.content))
    assert len(out.pages) == 2  # page count preserved; annotations flattened in
