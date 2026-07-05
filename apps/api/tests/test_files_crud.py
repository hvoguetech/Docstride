"""File asset upload-versioning + rename/move/delete (bead for the docs tree-view bugs).

Same-name re-upload must append a FileVersion (not duplicate the asset); rename/move/delete
are the new /folders/files/{id} endpoints. Uploads write blobs, so UPLOAD_DIR is pointed at
a tmp dir."""

import pytest

from app.api import folders as folders_api
from app.models.file import FileAsset, FileVersion


@pytest.fixture(autouse=True)
def _tmp_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(folders_api, "UPLOAD_DIR", str(tmp_path), raising=False)


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/folders"


def _upload(client, owner, repo, name, content=b"hello", folder_id=None):
    data = {} if folder_id is None else {"folder_id": folder_id}
    return client.post(f"{_base(owner, repo)}/files",
                       files={"file": (name, content, "text/plain")}, data=data)


def _mk_folder(client, owner, repo, name, parent_id=None):
    body = {"name": name}
    if parent_id:
        body["parent_id"] = parent_id
    r = client.post(_base(owner, repo), json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_same_name_upload_appends_version(client, db, owner, repo):
    r1 = _upload(client, owner, repo, "report.txt", b"v1")
    assert r1.status_code == 201, r1.text
    r2 = _upload(client, owner, repo, "report.txt", b"v2")
    assert r2.status_code == 201, r2.text
    # Same asset, not a duplicate.
    assert r1.json()["id"] == r2.json()["id"]
    assert db.query(FileAsset).filter(FileAsset.id == r1.json()["id"]).count() == 1
    versions = (db.query(FileVersion)
                .filter(FileVersion.file_asset_id == r1.json()["id"])
                .order_by(FileVersion.version_number).all())
    assert [v.version_number for v in versions] == [1, 2]


def test_same_name_different_folders_are_distinct(client, db, owner, repo):
    fid = _mk_folder(client, owner, repo, "sub")
    a = _upload(client, owner, repo, "a.txt")          # root
    b = _upload(client, owner, repo, "a.txt", folder_id=fid)  # in folder
    assert a.json()["id"] != b.json()["id"]            # name collision only within a folder


def test_rename_file(client, owner, repo):
    fid = _upload(client, owner, repo, "old.txt").json()["id"]
    r = client.patch(f"{_base(owner, repo)}/files/{fid}", json={"name": "new.txt"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "new.txt"


def test_move_file_to_folder_and_back(client, owner, repo):
    fid = _upload(client, owner, repo, "m.txt").json()["id"]
    dest = _mk_folder(client, owner, repo, "dest")
    r = client.patch(f"{_base(owner, repo)}/files/{fid}", json={"folder_id": dest})
    assert r.status_code == 200, r.text
    assert r.json()["folderId"] == dest
    # move back to root
    r2 = client.patch(f"{_base(owner, repo)}/files/{fid}", json={"folder_id": None})
    assert r2.status_code == 200 and r2.json()["folderId"] is None


def test_rename_collision_409(client, owner, repo):
    _upload(client, owner, repo, "taken.txt")
    other = _upload(client, owner, repo, "free.txt").json()["id"]
    r = client.patch(f"{_base(owner, repo)}/files/{other}", json={"name": "taken.txt"})
    assert r.status_code == 409


def test_delete_file(client, db, owner, repo):
    fid = _upload(client, owner, repo, "gone.txt").json()["id"]
    r = client.delete(f"{_base(owner, repo)}/files/{fid}")
    assert r.status_code == 204
    assert db.query(FileAsset).filter(FileAsset.id == fid).count() == 0
    assert db.query(FileVersion).filter(FileVersion.file_asset_id == fid).count() == 0


def test_upload_download_pdf_roundtrip(client, db, owner, repo):
    """A PDF uploads to the object store and downloads byte-for-byte.

    Regression: file bytes were written to an ephemeral, per-replica local dir
    (/app/uploads), so on Railway they vanished on redeploy and 404'd from other
    replicas. Bytes now live in the shared object store (blob_store / S3); the
    storage_key must be an object-store key, not an absolute local path."""
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    up = client.post(
        f"{_base(owner, repo)}/files",
        files={"file": ("requirements.pdf", pdf, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    fid = up.json()["id"]

    ver = (db.query(FileVersion).join(FileAsset)
           .filter(FileAsset.id == fid).first())
    assert ver.storage_key.startswith("files/")   # object-store key…
    assert not ver.storage_key.startswith("/")     # …not a local /app/uploads path
    assert ver.mime_type == "application/pdf"

    dl = client.get(f"{_base(owner, repo)}/files/{fid}/download")
    assert dl.status_code == 200, dl.text
    assert dl.content == pdf
    assert dl.headers["content-type"].startswith("application/pdf")
