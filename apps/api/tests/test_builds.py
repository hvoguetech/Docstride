"""Builds and reports with provenance (docs/agent-loop-plan.md, step 4): recording a file build or a URL for
the round, build numbers, built-from defaults, superseding, logged reads, checks against a build, the
download, events and validation.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import hashlib

import pytest

from app.models.artifact import Artifact, ArtifactRead
from app.models.file import FileAsset, FileVersion
from app.models.orchestration import EventOutbox

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"}, "produces": {"artifact": "apk"}},
    {"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
     "produces": {"check": "device_test"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


@pytest.fixture()
def crew(db, make_user, support_ws, ws_repo):
    from app.core.security import generate_api_key, set_user_api_key
    out = {}
    for name, role in (("coder", "developer"), ("builder", "builder"), ("tester", "tester")):
        a = make_user(user_type="agent")
        a.agent_workspace_id, a.agent_definition_key = support_ws.id, role
        set_user_api_key(a, generate_api_key())
        out[name] = a
    db.flush()
    return out


@pytest.fixture()
def mobile(client, support_ws, ws_repo):
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/tracks", json={"key": "mobile", "label": "Mobile", "phases": MOBILE})
    assert r.status_code == 201, r.text
    return r.json()


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _to_build(client, repo, issue, crew, commit="a1b2c3d4e5"):
    client.set_user(crew["coder"])
    assert _agent(client, repo, issue, "claim-issue").status_code == 200
    assert _agent(client, repo, issue, "hand-off", commit=commit).status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200


def _upload(db, repo, issue, user, name="app-release.apk", data=b"apk bytes"):
    """An uploaded, complete issue artifact (what attach_artifact leaves behind)."""
    from app.services.object_store import blob_store
    import uuid
    key = f"tests/{issue.id}/{uuid.uuid4()}/{name}"
    blob_store.put_bytes(key, data, "application/vnd.android.package-archive")
    fa = FileAsset(repository_id=repo.id, folder_id=None, name=name, uploader_id=user.id)
    db.add(fa)
    db.flush()
    db.add(FileVersion(file_asset_id=fa.id, version_number=1, storage_key=key, mime_type="application/octet-stream",
                       size_bytes=len(data), checksum=hashlib.sha256(data).hexdigest(), uploader_id=user.id))
    a = Artifact(repository_id=repo.id, file_asset_id=fa.id, owner_type="issue", owner_id=issue.id, kind="other",
                 upload_state="ready", created_by_id=user.id)
    db.add(a)
    db.flush()
    return a


def test_builds_carry_provenance(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _to_build(client, ws_repo, issue, crew)
    up = _upload(db, ws_repo, issue, crew["builder"])
    r = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "artifact_id": str(up.id), "pr": 14})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["build_number"] == 1 and b["round"] == 1 and b["phase"] == "build" and b["status"] == "ready"
    assert b["built_from"]["commit"] == "a1b2c3d4e5" and b["built_from"]["pr"] == 14       # the commit handed to the phase
    assert b["produced_by"]["username"] == crew["builder"].username and b["kind_label"] == "APK"
    assert b["sha256"] == hashlib.sha256(b"apk bytes").hexdigest() and b["name"] == "app-release.apk"
    assert b["download_path"].endswith(f"/builds/{up.id}/file")

    # a preview URL in the same round; a second APK supersedes the first and takes the next number
    r = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "preview_url", "url": "https://pr-14.preview.demo.app/"})
    assert r.status_code == 201 and r.json()["build_number"] == 1 and r.json()["name"] == "pr-14.preview.demo.app"
    up2 = _upload(db, ws_repo, issue, crew["builder"], data=b"apk v2")
    r = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "artifact_id": str(up2.id), "commit": "feedbeef01"})
    assert r.json()["build_number"] == 2 and r.json()["built_from"]["commit"] == "feedbeef01"
    listed = {(x["kind"], x["build_number"]): x for x in client.get(f"{_iss(ws_repo, issue)}/builds").json()["builds"]}
    assert listed[("apk", 1)]["status"] == "superseded" and listed[("apk", 2)]["status"] == "ready"
    # URL builds stay out of the old Artifacts list; file uploads are still there
    client.set_user(owner)
    r = client.get(f"{_iss(ws_repo, issue)}/assets")
    assert r.status_code == 200, r.text
    assert {a["id"] for a in r.json()} == {str(up.id), str(up2.id)}
    client.set_user(crew["builder"])

    # the builder hands the build on; the tester reads it and checks it
    assert _agent(client, ws_repo, issue, "hand-off", artifact_id=str(up2.id)).status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    # the hand-off names the build, not an id
    nxt = client.get(f"{_iss(ws_repo, issue)}/next").json()
    assert nxt["round"]["steps"][1]["about"]["artifact_text"] == "APK build #2"
    r = client.get(f"{_iss(ws_repo, issue)}/builds/{up2.id}")
    assert r.status_code == 200 and r.json()["read_by"] == [crew["tester"].username]
    f = client.get(f"{_iss(ws_repo, issue)}/builds/{up2.id}/file")
    assert f.status_code == 200 and f.content == b"apk v2"
    # asking for the build and then fetching its file is one read
    assert db.query(ArtifactRead).filter(ArtifactRead.artifact_id == up2.id).count() == 1
    r = client.post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "pass", "artifact_id": str(up2.id)})
    assert r.status_code == 201 and r.json()["check"]["target_text"] == "build #2"
    b2 = next(x for x in client.get(f"{_iss(ws_repo, issue)}/builds").json()["builds"] if x["id"] == str(up2.id))
    assert [(c["kind"], c["status"]) for c in b2["checks"]] == [("device_test", "pass")]
    assert "artifact_ready" in {e.event_type for e in db.query(EventOutbox).all()}


def test_build_rules(client, db, ws_repo, mobile, crew, make_issue, make_user):
    issue, other = make_issue(), make_issue()
    _to_build(client, ws_repo, issue, crew)
    base = f"{_iss(ws_repo, issue)}/builds"
    assert client.post(base, json={"kind": "apk"}).status_code == 422                                        # nothing given
    assert client.post(base, json={"kind": "apk", "url": "https://x.dev", "artifact_id": "x"}).status_code == 422
    assert client.post(base, json={"kind": "APK file", "url": "https://x.dev"}).status_code == 422
    assert client.post(base, json={"kind": "preview_url", "url": "ftp://x.dev"}).status_code == 422
    assert client.post(base, json={"kind": "apk", "url": "https://x.dev", "sha256": "abc"}).status_code == 422
    elsewhere = _upload(db, ws_repo, other, crew["builder"])
    assert client.post(base, json={"kind": "apk", "artifact_id": str(elsewhere.id)}).status_code == 404     # another issue's upload
    pending = _upload(db, ws_repo, issue, crew["builder"])
    pending.upload_state = "pending"
    db.flush()
    assert client.post(base, json={"kind": "apk", "artifact_id": str(pending.id)}).status_code == 409
    assert client.get(f"{base}/{elsewhere.id}").status_code == 404
    r = client.post(base, json={"kind": "preview_url", "url": "https://pr-1.preview.dev"})
    assert client.get(f"{base}/{r.json()['id']}/file").status_code == 404                                   # a link has no file


def test_builder_uploads_through_the_local_store(client, db, ws_repo, mobile, crew, make_issue, owner):
    """attach_artifact's three calls (init, the local-store byte upload, complete) are all the attach_artifact
    tool — a builder may upload on a dev setup with no S3, where the bytes go through the API."""
    from app.services import ros_tools
    from app.services.object_store import blob_store
    for method, path in (("POST", "/api/v1/repos/{owner}/{repo}/issues/{number}/assets"),
                         ("PUT", "/api/v1/repos/{owner}/{repo}/assets/{artifact_id}/upload-local"),
                         ("POST", "/api/v1/repos/{owner}/{repo}/assets/{artifact_id}/complete")):
        assert ros_tools.resolve_tool(method, path) == "attach_artifact", path
    if blob_store.presign_put("probe/key", "application/octet-stream", 60):
        pytest.skip("the store presigns uploads; the local fallback isn't used")
    issue = make_issue()
    _to_build(client, ws_repo, issue, crew)
    client.set_user(owner)   # (repo access for the test's agents is RBAC, not under test here)
    r = client.post(f"{_iss(ws_repo, issue)}/assets", json={"name": "app-release.apk", "kind": "other",
                                                            "content_type": "application/vnd.android.package-archive"})
    assert r.status_code == 200, r.text
    init = r.json()
    assert client.put(init["upload_url"], content=b"apk bytes").status_code == 200
    r = client.post(f"{_repo(ws_repo)}/assets/{init['artifact_id']}/complete", json={})
    assert r.status_code == 200, r.text
    client.set_user(crew["builder"])
    r = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "artifact_id": init["artifact_id"]})
    assert r.status_code == 201 and r.json()["build_number"] == 1 and r.json()["size_bytes"] == len(b"apk bytes")


def test_local_upload_url_is_already_prefixed_so_clients_must_not_add_api_v1(client, db, ws_repo, mobile, crew, make_issue, owner):
    """The init response's `upload_url` (local-store mode) starts with /api/v1 — the web app and the MCP server
    PUT to it as given. Putting another /api/v1 in front of it (which they once did) is a 404, i.e. every local
    upload failed. This pins the contract those clients rely on."""
    from app.services.object_store import blob_store
    if blob_store.presign_put("probe/key", "application/octet-stream", 60):
        pytest.skip("the store presigns uploads; the local fallback isn't used")
    issue = make_issue()
    _to_build(client, ws_repo, issue, crew)
    client.set_user(owner)
    r = client.post(f"{_iss(ws_repo, issue)}/assets", json={"name": "notes.txt", "kind": "other", "content_type": "text/plain"})
    assert r.status_code == 200, r.text
    init = r.json()
    assert init["is_presigned"] is False
    assert init["upload_url"].startswith("/api/v1/repos/") and init["upload_url"].endswith("/upload-local")
    assert client.put("/api/v1" + init["upload_url"], content=b"hello").status_code == 404     # the old, doubled address
    assert client.put(init["upload_url"], content=b"hello").status_code == 200                   # the address as given


def _init_local_upload(client, ws_repo, issue, name="notes.txt"):
    r = client.post(f"{_iss(ws_repo, issue)}/assets", json={"name": name, "kind": "other", "content_type": "text/plain"})
    assert r.status_code == 200, r.text
    return r.json()


def test_deleting_an_artifact_removes_it_its_file_and_the_file_versions(client, db, ws_repo, mobile, crew, make_issue, owner):
    """Deleting an uploaded artifact (the Delete control on an issue's Artifacts list) was a 500 — the file's
    versions were left for the ORM to detach, which the NOT NULL file_asset_id refuses — so nothing could be removed."""
    from app.services.object_store import blob_store
    if blob_store.presign_put("probe/key", "application/octet-stream", 60):
        pytest.skip("the store presigns uploads; the local fallback isn't used")
    issue = make_issue()
    _to_build(client, ws_repo, issue, crew)
    client.set_user(owner)
    init = _init_local_upload(client, ws_repo, issue)
    assert client.put(init["upload_url"], content=b"hello").status_code == 200
    assert client.post(f"{_repo(ws_repo)}/assets/{init['artifact_id']}/complete", json={}).status_code == 200
    art = db.query(Artifact).filter(Artifact.id == init["artifact_id"]).one()
    fa_id = art.file_asset_id
    assert db.query(FileVersion).filter(FileVersion.file_asset_id == fa_id).count() == 1

    r = client.delete(f"{_repo(ws_repo)}/assets/{init['artifact_id']}")
    assert r.status_code == 204, r.text

    db.expire_all()
    assert db.query(Artifact).filter(Artifact.id == init["artifact_id"]).count() == 0
    assert db.query(FileAsset).filter(FileAsset.id == fa_id).count() == 0
    assert db.query(FileVersion).filter(FileVersion.file_asset_id == fa_id).count() == 0
    assert client.get(f"{_iss(ws_repo, issue)}/assets").json() == []
    assert client.delete(f"{_repo(ws_repo)}/assets/{init['artifact_id']}").status_code == 404        # already gone


def test_deleting_an_artifact_whose_upload_never_finished(client, db, ws_repo, mobile, crew, make_issue, owner):
    """A failed or abandoned upload leaves a pending artifact; it can be deleted too."""
    from app.services.object_store import blob_store
    if blob_store.presign_put("probe/key", "application/octet-stream", 60):
        pytest.skip("the store presigns uploads; the local fallback isn't used")
    issue = make_issue()
    _to_build(client, ws_repo, issue, crew)
    client.set_user(owner)
    init = _init_local_upload(client, ws_repo, issue, "half.txt")
    assert client.delete(f"{_repo(ws_repo)}/assets/{init['artifact_id']}").status_code == 204
    db.expire_all()
    assert db.query(Artifact).filter(Artifact.id == init["artifact_id"]).count() == 0
