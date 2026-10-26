"""Document lifecycle: version labels (unique per document), custom stages (mapped to phases), and
the one-way GitHub mirror (commit SHA recorded per revision).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.document import DocumentRevision


@pytest.fixture(autouse=True)
def _repo_member_access(monkeypatch):
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)


@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _bump(db, doc, number: int) -> DocumentRevision:
    rev = DocumentRevision(document_id=doc.id, revision_number=number, editor_id=doc.author_id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="", content_text=f"v{number}")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def _docs(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents"


# ── version labels ─────────────────────────────────────────────────────────────

def test_default_labels_seeded(client, support_ws):
    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/version-labels")
    assert r.status_code == 200, r.text
    labels = {l["key"]: l for l in r.json()}
    assert set(labels) == {"dev", "qa", "production"}
    assert labels["production"]["protected"] is True


def test_label_moves_between_versions_and_is_unique(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc()            # v1
    _bump(db, doc, 2)
    base = f"{_docs(owner, ws_repo)}/{doc.id}"
    r = client.put(f"{base}/labels/qa", json={"revision_number": 1})
    assert r.status_code == 200 and r.json()["moved"] is True
    r = client.put(f"{base}/labels/qa", json={"revision_number": 2})
    assert r.json()["previous_revision_number"] == 1

    revs = client.get(f"{base}/revisions").json()
    by_num = {x["revision_number"]: [l["key"] for l in x["labels"]] for x in revs}
    assert by_num[2] == ["qa"] and by_num[1] == []        # moved, not duplicated

    at = client.get(f"{base}/at/qa")
    assert at.status_code == 200 and at.json()["revision_number"] == 2
    assert client.delete(f"{base}/labels/qa").status_code == 204
    assert client.get(f"{base}/at/qa").status_code == 404


def test_a_version_can_carry_several_labels(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = f"{_docs(owner, ws_repo)}/{doc.id}"
    for key in ("dev", "qa"):
        assert client.put(f"{base}/labels/{key}", json={"revision_number": 1}).status_code == 200
    revs = client.get(f"{base}/revisions").json()
    assert sorted(l["key"] for l in revs[0]["labels"]) == ["dev", "qa"]


def test_protected_label_is_human_only(client, owner, ws_repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc()
    base = f"{_docs(owner, ws_repo)}/{doc.id}"
    client.set_user(agent_user)
    assert client.put(f"{base}/labels/production", json={"revision_number": 1}).status_code == 403
    assert client.put(f"{base}/labels/dev", json={"revision_number": 1}).status_code == 200


def test_unknown_version_or_label_404(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = f"{_docs(owner, ws_repo)}/{doc.id}"
    assert client.put(f"{base}/labels/qa", json={"revision_number": 9}).status_code == 404
    assert client.put(f"{base}/labels/nope", json={"revision_number": 1}).status_code == 404


def test_workspace_label_management_is_manager_only(client, support_ws, agent_user, make_user):
    url = f"/api/v1/workspaces/{support_ws.slug}/version-labels"
    r = client.post(url, json={"name": "Staging", "color": "#3B82F6"})
    assert r.status_code == 201 and r.json()["key"] == "staging"
    assert client.post(url, json={"name": "staging"}).status_code == 409
    client.set_user(make_user())
    assert client.post(url, json={"name": "uat"}).status_code == 403


# ── stages ─────────────────────────────────────────────────────────────────────

def test_default_stage_follows_readiness(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc()
    got = client.get(f"{_docs(owner, ws_repo)}/{doc.id}").json()["stage"]
    assert got["key"] == "draft" and got["phase"] == "editing"
    doc.readiness = "in_review"
    db.flush()
    assert client.get(f"{_docs(owner, ws_repo)}/{doc.id}").json()["stage"]["key"] == "in_review"


def test_custom_stage_within_phase_and_cross_phase_refused(client, owner, ws_repo, support_ws, make_spec_doc, db):
    stages = f"/api/v1/workspaces/{support_ws.slug}/document-stages"
    r = client.post(stages, json={"name": "Legal Review", "phase": "review"})
    assert r.status_code == 201, r.text
    assert client.post(stages, json={"name": "Ready for Code", "phase": "approved"}).status_code == 201
    assert client.post(stages, json={"name": "Bad", "phase": "nonsense"}).status_code == 422

    doc = make_spec_doc(readiness="in_review")
    base = f"{_docs(owner, ws_repo)}/{doc.id}"
    ok = client.put(f"{base}/stage", json={"stage_key": "legal-review"})
    assert ok.status_code == 200 and ok.json()["name"] == "Legal Review"
    assert client.get(base).json()["stage"]["key"] == "legal-review"

    cross = client.put(f"{base}/stage", json={"stage_key": "ready-for-code"})
    assert cross.status_code == 409 and "approve" in cross.json()["detail"]

    # A phase change made elsewhere (approval) lands on that phase's first stage.
    doc.readiness = "agent_ready"
    db.flush()
    assert client.get(base).json()["stage"]["phase"] == "approved"


def test_each_phase_keeps_a_stage(client, support_ws):
    stages = f"/api/v1/workspaces/{support_ws.slug}/document-stages"
    client.get(stages)
    assert client.delete(f"{stages}/draft").status_code == 409


# ── GitHub mirror ──────────────────────────────────────────────────────────────

def test_mirror_commits_live_revision_and_records_sha(db, ws_repo, support_ws, make_spec_doc, monkeypatch):
    from app.models.document_lifecycle import GitHubDocMirror
    from app.services import github_doc_mirror, github_install
    from app.services.connectors import github_api

    db.add(GitHubDocMirror(workspace_id=support_ws.id, repo_full_name="acme/docs", branch="main", base_path="specs"))
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    calls = {}
    monkeypatch.setattr(github_install, "installation_token", lambda db, ws: "tok")
    monkeypatch.setattr(github_api, "get_file_sha", lambda *a, **k: None)

    def fake_put(token, owner, repo, path, *, content, message, branch, sha=None):
        calls.update(owner=owner, repo=repo, path=path, content=content, branch=branch)
        return {"commit": {"sha": "abc123def456"}}
    monkeypatch.setattr(github_api, "put_file", fake_put)

    out = github_doc_mirror.mirror_revision(db, str(rev.id))
    assert out["commit"] == "abc123def456"
    assert (calls["owner"], calls["repo"], calls["branch"]) == ("acme", "docs", "main")
    assert calls["path"].startswith("specs/") and calls["path"].endswith(".md")
    assert f"atlas_document_id: {doc.id}" in calls["content"]
    db.refresh(rev)
    assert rev.git_commit_sha == "abc123def456" and rev.git_sync_error is None


def test_mirror_skips_when_not_configured(db, ws_repo, make_spec_doc):
    from app.services import github_doc_mirror
    doc = make_spec_doc()
    assert github_doc_mirror.mirror_revision(db, str(doc.current_revision_id)) == {"skipped": "mirror not configured"}


def test_live_version_change_is_queued_after_commit(db, ws_repo, make_spec_doc, monkeypatch):
    from app.services import github_doc_mirror
    queued = []
    monkeypatch.setattr(github_doc_mirror, "_enqueue", lambda rid: queued.append(rid))
    doc = make_spec_doc()
    rev = _bump(db, doc, 2)
    assert str(rev.id) in db.info.get(github_doc_mirror._PENDING, set())
    github_doc_mirror._after_commit(db)        # what SQLAlchemy runs on COMMIT
    assert str(rev.id) in queued
