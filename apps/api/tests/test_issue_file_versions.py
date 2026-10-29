"""Versioned issue files and "built from" provenance (docs/agent-work-journal-plan.md, part I).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue_event import IssueEvent
from app.models.issue_file import IssueFileRead, WorkInput

MOCK_V1 = b'{"users": [{"id": 1}]}'
MOCK_V2 = b'{"users": [{"id": 1}, {"id": 2}]}'


@pytest.fixture(autouse=True)
def _agent_has_repo_access(monkeypatch):
    """The test agent isn't a workspace member; the PR-link and download routes check repo access by
    workspace role, so let it through (access control isn't what these tests are about)."""
    import app.api.attachments as attachments_api
    import app.api.linked_prs as linked_prs_api
    for mod in (attachments_api, linked_prs_api):
        monkeypatch.setattr(mod, "ensure_repo_access", lambda *a, **k: None)


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues"


def _claim(db, issue, user):
    from sqlalchemy import func
    issue.is_locked, issue.locked_by_id, issue.locked_at, issue.status = True, user.id, func.now(), "in_progress"
    db.flush()


def _upload(client, repo, issue, name="mock-data.json", content=MOCK_V1, **form):
    return client.post(f"{_base(repo)}/{issue.number}/files", files={"file": (name, content, "application/json")},
                       data={k: v for k, v in form.items() if v is not None})


def _new_version(client, repo, issue, file_id, content=MOCK_V2, note="added user 2"):
    return client.post(f"{_base(repo)}/{issue.number}/files/{file_id}/versions",
                       files={"file": ("mock-data.json", content, "application/json")}, data={"note": note})


def _link_pr(client, repo, issue, n=42):
    return client.post(f"{_base(repo)}/{issue.number}/prs",
                       json={"github_pr_number": n, "github_pr_url": f"https://github.com/x/y/pull/{n}", "title": "PR"})


def test_new_version_supersedes_and_leaves_other_files(client, repo, make_issue):
    """AC-I1."""
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    other = _upload(client, repo, issue, name="design.txt", content=b"layout").json()
    v2 = _new_version(client, repo, issue, v1["id"])
    assert v2.status_code == 201, v2.text
    v2 = v2.json()
    assert v2["version"] == 2 and v2["asset_id"] == v1["asset_id"] and v2["note"] == "added user 2"
    hist = client.get(f"{_base(repo)}/{issue.number}/files", params={"include_history": "true"}).json()["files"]
    by = {(f["name"], f["version"]): f for f in hist}
    assert by[("mock-data.json", 1)]["status"] == "superseded" and by[("mock-data.json", 1)]["url"]
    assert by[("mock-data.json", 2)]["status"] == "current"
    assert by[("design.txt", 1)]["status"] == "current" and by[("design.txt", 1)]["id"] == other["id"]
    assert v2["sha256"] and v2["sha256"] != v1["sha256"]


def test_same_name_upload_asks_then_honours_choice(client, repo, make_issue):
    issue = make_issue()
    _upload(client, repo, issue)
    clash = _upload(client, repo, issue, content=MOCK_V2)
    assert clash.status_code == 409 and clash.json()["detail"]["existing"]["name"] == "mock-data.json"
    as_version = _upload(client, repo, issue, content=MOCK_V2, mode="new_version")
    assert as_version.status_code == 201 and as_version.json()["version"] == 2
    both = _upload(client, repo, issue, content=b"{}", mode="separate")
    assert both.status_code == 201 and both.json()["version"] == 1
    names = [f["name"] for f in client.get(f"{_base(repo)}/{issue.number}/files").json()["files"]]
    assert names.count("mock-data.json") == 2


def test_list_current_only_and_agent_cannot_deprecate(client, db, repo, make_issue, agent_user):
    """AC-I2."""
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    _new_version(client, repo, issue, v1["id"])
    client.set_user(agent_user)
    cur = client.get(f"{_base(repo)}/{issue.number}/files").json()["files"]
    assert [(f["name"], f["version"]) for f in cur] == [("mock-data.json", 2)]
    allv = client.get(f"{_base(repo)}/{issue.number}/files", params={"include_history": "true"}).json()["files"]
    assert {(f["version"], f["status"]) for f in allv} == {(1, "superseded"), (2, "current")}
    r = client.post(f"{_base(repo)}/{issue.number}/files/{v1['asset_id']}/deprecate", json={"reason": "old"})
    assert r.status_code == 403


def test_read_inline_and_logged_with_run(client, db, repo, make_issue, agent_user):
    """AC-I3."""
    from app.models.agent_trace import AgentRun
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    run = AgentRun(issue_id=issue.id, repository_id=repo.id, agent_user_id=agent_user.id, status="running")
    db.add(run)
    db.flush()
    client.set_user(agent_user)
    r = client.get(f"{_base(repo)}/{issue.number}/files/{v1['id']}/read")
    assert r.status_code == 200, r.text
    assert r.json()["inline"] is True and r.json()["content"] == MOCK_V1.decode()
    reads = db.query(IssueFileRead).filter(IssueFileRead.issue_id == issue.id).all()
    assert len(reads) == 1 and reads[0].reader_id == agent_user.id and reads[0].run_id == run.id


def test_download_counts_as_agent_read(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    client.set_user(agent_user)
    client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/attachments/{v1['id']}/download")
    reads = db.query(IssueFileRead).filter(IssueFileRead.issue_id == issue.id).all()
    assert [r.via for r in reads] == ["download"]


def test_pr_snapshot_goes_stale_and_feedback_says_so(client, db, repo, make_issue, agent_user, owner):
    """AC-I4."""
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    _upload(client, repo, issue, name="unused.txt", content=b"x")
    client.set_user(agent_user)
    _claim(db, issue, agent_user)
    client.get(f"{_base(repo)}/{issue.number}/files/{v1['id']}/read")
    assert _link_pr(client, repo, issue).status_code == 201
    snap = db.query(WorkInput).filter(WorkInput.issue_id == issue.id).one()
    files = {f["name"]: f for f in snap.files}
    assert files["mock-data.json"]["version"] == 1 and files["mock-data.json"]["read"] is True
    assert files["unused.txt"]["read"] is False
    client.get(f"{_base(repo)}/{issue.number}/feedback")       # move the agent's cursor

    client.set_user(owner)
    _new_version(client, repo, issue, v1["id"])
    built = client.get(f"{_base(repo)}/{issue.number}/built-from").json()
    assert built[0]["output_ref"] == "42" and built[0]["stale"] is True
    assert built[0]["stale_inputs"][0]["built_from"] == 1 and built[0]["stale_inputs"][0]["now"] == 2

    client.set_user(agent_user)
    fb = client.get(f"{_base(repo)}/{issue.number}/feedback").json()
    assert any(i["type"] == "file" and i["change"] == "new_version" and i["file"]["version"] == 2 for i in fb["items"])
    assert fb["built_from_stale"] and fb["built_from_stale"][0]["output_ref"] == "42"


def test_relinking_pr_refreshes_its_snapshot(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    client.set_user(agent_user)
    _claim(db, issue, agent_user)
    _link_pr(client, repo, issue)
    client.get(f"{_base(repo)}/{issue.number}/files/{v1['id']}/read")
    _link_pr(client, repo, issue)
    snap = db.query(WorkInput).filter(WorkInput.issue_id == issue.id).one()
    assert snap.files[0]["read"] is True


def test_dev_done_records_snapshot(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    client.set_user(agent_user)
    _claim(db, issue, agent_user)
    client.get(f"{_base(repo)}/{issue.number}/files/{v1['id']}/read")
    r = client.post(f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/mark-dev-done",
                    params={"issue_number": issue.number})
    assert r.status_code == 200, r.text
    snap = db.query(WorkInput).filter(WorkInput.issue_id == issue.id, WorkInput.output_kind == "dev_done").one()
    assert snap.files[0]["read"] is True and snap.files[0]["version"] == 1


def test_people_get_no_snapshot(client, db, repo, make_issue):
    issue = make_issue()
    _upload(client, repo, issue)
    _link_pr(client, repo, issue)
    assert db.query(WorkInput).filter(WorkInput.issue_id == issue.id).count() == 0


def test_deprecate_restore_round_trip_and_logged(client, db, repo, make_issue):
    """AC-I5."""
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    assert client.post(f"{_base(repo)}/{issue.number}/files/{v1['id']}/deprecate", json={"reason": " "}).status_code == 422
    d = client.post(f"{_base(repo)}/{issue.number}/files/{v1['id']}/deprecate", json={"reason": "wrong schema"})
    assert d.status_code == 200 and d.json()["status"] == "deprecated" and d.json()["deprecated_reason"] == "wrong schema"
    assert client.get(f"{_base(repo)}/{issue.number}/files").json()["files"] == []
    r = client.post(f"{_base(repo)}/{issue.number}/files/{v1['id']}/restore")
    assert r.status_code == 200 and r.json()["status"] == "current"
    types = [e.event_type for e in db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id).all()]
    assert "file_deprecated" in types and "file_restored" in types and "file_uploaded" in types


def test_changed_since_last_look(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    v1 = _upload(client, repo, issue).json()
    client.set_user(agent_user)
    first = client.get(f"{_base(repo)}/{issue.number}/files").json()
    assert first["changed_since_last_look"] == []
    client.set_user(owner)
    _new_version(client, repo, issue, v1["id"])
    client.set_user(agent_user)
    again = client.get(f"{_base(repo)}/{issue.number}/files").json()
    assert [(c["change"], c["version"]) for c in again["changed_since_last_look"]] == [("new_version", 2)]
    assert client.get(f"{_base(repo)}/{issue.number}/files").json()["changed_since_last_look"] == []


def test_listing_files_does_not_move_feedback_cursor(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    client.post(f"{_base(repo)}/{issue.number}/comments", json={"body": "use the v1 mock"})
    _upload(client, repo, issue)
    client.set_user(agent_user)
    client.get(f"{_base(repo)}/{issue.number}/files")
    fb = client.get(f"{_base(repo)}/{issue.number}/feedback").json()
    assert any(i.get("body") == "use the v1 mock" for i in fb["items"])


def test_agent_links_go_through_atlas_even_with_presigned_storage(client, db, repo, make_issue, agent_user, monkeypatch):
    """M1.1 (docs/agent-readiness-plan.md): with S3-style presigned links available, people get the
    presigned link but agents get the Atlas download route — so a download they make is logged and the
    snapshot marks the file read."""
    from app.services import object_store
    monkeypatch.setattr(object_store.blob_store, "presign_get", lambda key, download_name=None: "https://s3.example/signed")
    issue = make_issue()
    _upload(client, repo, issue)
    person_url = client.get(f"{_base(repo)}/{issue.number}/files").json()["files"][0]["url"]
    assert person_url == "https://s3.example/signed"

    client.set_user(agent_user)
    _claim(db, issue, agent_user)
    f = client.get(f"{_base(repo)}/{issue.number}/files").json()["files"][0]
    assert f["url"] == f"/api/v1/repos/{repo.owner.username}/{repo.name}/attachments/{f['id']}/download"
    r = client.get(f["url"], follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "https://s3.example/signed"
    _link_pr(client, repo, issue, n=7)
    snap = db.query(WorkInput).filter(WorkInput.issue_id == issue.id).one()
    assert snap.files[0]["read"] is True
