"""Outbound sync (atlas → Linear) — P2 (#415).

Engine idempotency + link stamping + transient propagation via a FakeProvider; Linear
mutation payload construction with monkeypatched httpx; and the mapping/resync API.
"""

from __future__ import annotations

import uuid

import pytest

from app.models.issue import Issue, IssueState, IssuePriority
from app.models.repository import Repository, RepositoryVisibility
from app.models.sync_integration import IssueSyncLink, ProjectSyncMapping
from app.services import linear_install
from app.services.connectors import linear_api
from app.services.sync import engine
from app.services.sync.provider import ExternalRef, SyncTransientError


class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = str(self._payload)

    def json(self):
        return self._payload


class FakeProvider:
    """Duck-typed stand-in for LinearProvider — records outbound calls."""
    provider_key = "linear"

    def __init__(self, fail=False):
        self.fail = fail
        self.creates, self.updates, self.comments, self.comment_updates = [], [], [], []

    def create_issue(self, conn, maps, external_project_id, issue):
        if self.fail:
            raise SyncTransientError("boom")
        self.creates.append((external_project_id, issue))
        n = len(self.creates)
        return ExternalRef(external_id=f"lin_{n}", external_key=f"ENG-{n}",
                           external_url=f"https://linear.app/{n}")

    def update_issue(self, conn, maps, external_project_id, external_id, issue):
        self.updates.append((external_id, issue))
        return ExternalRef(external_id=external_id)

    def create_comment(self, conn, external_issue_id, comment):
        self.comments.append((external_issue_id, comment))
        return ExternalRef(external_id=f"cmt_{len(self.comments)}")

    def update_comment(self, conn, external_comment_id, comment):
        self.comment_updates.append((external_comment_id, comment))
        return ExternalRef(external_id=external_comment_id)


STATUS_MAP = {"open": "s_open", "in_progress": "s_prog", "closed": "s_done"}


@pytest.fixture()
def synced_repo(db, owner, support_ws):
    r = Repository(owner_id=owner.id, name=f"repo_{uuid.uuid4().hex[:8]}",
                   visibility=RepositoryVisibility.PRIVATE, workspace_id=support_ws.id)
    db.add(r)
    db.flush()
    return r


@pytest.fixture()
def connected(db, support_ws):
    """A stored Linear connection so the engine resolves a token."""
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "o1"})


@pytest.fixture()
def mapping(db, synced_repo, support_ws):
    m = ProjectSyncMapping(workspace_id=support_ws.id, repository_id=synced_repo.id,
                           provider="linear", external_project_id="team_1",
                           status_map=STATUS_MAP, enabled=True)
    db.add(m)
    db.flush()
    return m


@pytest.fixture()
def fake_provider(monkeypatch):
    fp = FakeProvider()
    monkeypatch.setattr(engine, "get_provider", lambda key: fp)
    return fp


_n = {"i": 5000}


def _make_issue(db, repo, owner, *, title="Fix it", status="open",
                priority=IssuePriority.NORMAL, itype="task"):
    _n["i"] += 1
    issue = Issue(repository_id=repo.id, number=_n["i"], title=title, author_id=owner.id,
                  state=IssueState.OPEN, status=status, priority=priority, type=itype)
    db.add(issue)
    db.flush()
    return issue


def _link(db, entity_type, entity_id):
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == "linear",
                    IssueSyncLink.entity_type == entity_type,
                    IssueSyncLink.entity_id == entity_id).first())


# ── engine: issues ────────────────────────────────────────────────────────────────
def test_push_creates_remote_and_link(db, synced_repo, owner, connected, mapping, fake_provider):
    issue = _make_issue(db, synced_repo, owner)
    engine.push_issue(db, issue.id)
    assert len(fake_provider.creates) == 1
    link = _link(db, "issue", issue.id)
    assert link is not None and link.external_id == "lin_1"
    assert link.origin == "atlas" and link.last_direction == "outbound"
    assert link.sync_hash and link.last_synced_at is not None


def test_push_is_idempotent_when_unchanged(db, synced_repo, owner, connected, mapping, fake_provider):
    issue = _make_issue(db, synced_repo, owner)
    engine.push_issue(db, issue.id)
    engine.push_issue(db, issue.id)               # no change → hash matches → skip
    assert len(fake_provider.creates) == 1 and len(fake_provider.updates) == 0


def test_push_updates_on_change(db, synced_repo, owner, connected, mapping, fake_provider):
    issue = _make_issue(db, synced_repo, owner)
    engine.push_issue(db, issue.id)
    issue.title = "Changed title"
    db.flush()
    engine.push_issue(db, issue.id)
    assert len(fake_provider.creates) == 1 and len(fake_provider.updates) == 1


def test_unmapped_repo_is_noop(db, synced_repo, owner, connected, fake_provider):
    issue = _make_issue(db, synced_repo, owner)   # no ProjectSyncMapping fixture here
    engine.push_issue(db, issue.id)
    assert len(fake_provider.creates) == 0 and _link(db, "issue", issue.id) is None


def test_pull_only_mapping_is_noop(db, synced_repo, owner, connected, mapping, fake_provider):
    mapping.direction = "pull"
    db.flush()
    issue = _make_issue(db, synced_repo, owner)
    engine.push_issue(db, issue.id)
    assert len(fake_provider.creates) == 0


def test_no_token_is_noop(db, synced_repo, owner, mapping, fake_provider):
    # no `connected` fixture → no Linear token for the workspace
    issue = _make_issue(db, synced_repo, owner)
    engine.push_issue(db, issue.id)
    assert len(fake_provider.creates) == 0 and _link(db, "issue", issue.id) is None


def test_transient_error_propagates_for_retry(db, synced_repo, owner, connected, mapping, monkeypatch):
    monkeypatch.setattr(engine, "get_provider", lambda key: FakeProvider(fail=True))
    issue = _make_issue(db, synced_repo, owner)
    with pytest.raises(SyncTransientError):
        engine.push_issue(db, issue.id)


# ── engine: comments ──────────────────────────────────────────────────────────────
def test_push_comment_creates_issue_then_comment(db, synced_repo, owner, connected, mapping, fake_provider):
    from app.models.issue import Comment
    issue = _make_issue(db, synced_repo, owner)
    comment = Comment(issue_id=issue.id, author_id=owner.id, body="a remark")
    db.add(comment)
    db.flush()
    engine.push_comment(db, comment.id)
    # parent issue got synced first, then the comment
    assert len(fake_provider.creates) == 1 and len(fake_provider.comments) == 1
    clink = _link(db, "comment", comment.id)
    assert clink is not None and clink.external_id == "cmt_1"
    assert fake_provider.comments[0][0] == "lin_1"      # attached to the issue's remote id


# ── linear_api mutation payloads ──────────────────────────────────────────────────
def test_create_issue_builds_input(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return _FakeResp(200, {"data": {"issueCreate": {"success": True,
                        "issue": {"id": "i1", "identifier": "ENG-1", "url": "u"}}}})

    monkeypatch.setattr(linear_api.httpx, "post", fake_post)
    res = linear_api.create_issue("tok", team_id="t1", title="T", description="D",
                                  state_id="s1", priority=2, assignee_id="u1", label_ids=["l1"])
    assert res["identifier"] == "ENG-1"
    inp = captured["json"]["variables"]["input"]
    assert inp == {"teamId": "t1", "title": "T", "description": "D", "stateId": "s1",
                   "priority": 2, "assigneeId": "u1", "labelIds": ["l1"]}


def test_create_issue_omits_unset_fields(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return _FakeResp(200, {"data": {"issueCreate": {"success": True, "issue": {"id": "i1"}}}})

    monkeypatch.setattr(linear_api.httpx, "post", fake_post)
    linear_api.create_issue("tok", team_id="t1", title="T")
    inp = captured["json"]["variables"]["input"]
    assert inp == {"teamId": "t1", "title": "T"}        # no None stateId/priority/etc.


def test_mutation_failure_returns_none(monkeypatch):
    monkeypatch.setattr(linear_api.httpx, "post", lambda *a, **k: _FakeResp(
        200, {"data": {"issueCreate": {"success": False, "issue": None}}}))
    assert linear_api.create_issue("tok", team_id="t1", title="T") is None


# ── mapping + resync API ──────────────────────────────────────────────────────────
def test_mapping_upsert_and_list(client, synced_repo, owner):
    slug_owner = owner.username
    body = {"external_project_id": "team_1", "external_project_name": "Eng",
            "status_map": STATUS_MAP, "direction": "both", "auto_close_policy": "human_gated",
            "enabled": True}
    r = client.put(f"/api/v1/repos/{slug_owner}/{synced_repo.name}/sync/linear", json=body)
    assert r.status_code == 200 and r.json()["external_project_id"] == "team_1"
    r2 = client.get(f"/api/v1/repos/{slug_owner}/{synced_repo.name}/sync")
    assert r2.status_code == 200 and len(r2.json()) == 1
    assert r2.json()[0]["status_map"]["closed"] == "s_done"


def test_mapping_upsert_is_idempotent(client, synced_repo, owner):
    base = f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear"
    body = {"external_project_id": "team_1"}
    client.put(base, json=body)
    client.put(base, json={"external_project_id": "team_2"})
    r = client.get(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync")
    assert len(r.json()) == 1 and r.json()[0]["external_project_id"] == "team_2"


def test_mapping_validation(client, synced_repo, owner):
    base = f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync"
    assert client.put(f"{base}/notaprovider", json={"external_project_id": "t"}).status_code == 400
    assert client.put(f"{base}/linear",
                      json={"external_project_id": "t", "direction": "sideways"}).status_code == 400
    assert client.put(f"{base}/linear",
                      json={"external_project_id": "t", "auto_close_policy": "yolo"}).status_code == 400


def test_mapping_delete(client, db, synced_repo, owner, support_ws):
    m = ProjectSyncMapping(workspace_id=support_ws.id, repository_id=synced_repo.id,
                           provider="linear", external_project_id="team_1", enabled=True)
    db.add(m)
    db.flush()
    r = client.delete(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear")
    assert r.status_code == 204
    assert client.get(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync").json() == []


def test_resync_enqueues(client, db, synced_repo, owner, support_ws, monkeypatch):
    m = ProjectSyncMapping(workspace_id=support_ws.id, repository_id=synced_repo.id,
                           provider="linear", external_project_id="team_1", enabled=True)
    db.add(m)
    _make_issue(db, synced_repo, owner)
    _make_issue(db, synced_repo, owner)
    db.flush()
    calls = []
    import app.api.sync as sync_api
    monkeypatch.setattr(sync_api.dispatch, "push_issue", lambda iid: calls.append(iid))
    r = client.post(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear/resync")
    assert r.status_code == 200 and r.json()["enqueued"] == 2 and len(calls) == 2


def test_resync_without_mapping_400(client, synced_repo, owner):
    r = client.post(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear/resync")
    assert r.status_code == 400


def test_projects_discovery(client, db, synced_repo, owner, support_ws, monkeypatch):
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "o1"})
    import app.api.sync as sync_api
    from app.services.sync.provider import ExternalProject, ExternalState

    class P:
        def list_projects(self, token):
            return [ExternalProject(id="t1", name="Eng", key="ENG")]

        def list_states(self, token, pid):
            return [ExternalState(id="s1", name="Todo", type="unstarted")]

    monkeypatch.setattr(sync_api, "get_provider", lambda k: P())
    base = f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear"
    r = client.get(f"{base}/projects")
    assert r.status_code == 200 and r.json()[0]["id"] == "t1"
    r2 = client.get(f"{base}/projects/t1/states")
    assert r2.status_code == 200 and r2.json()[0]["name"] == "Todo"


def test_projects_discovery_not_connected(client, synced_repo, owner):
    r = client.get(f"/api/v1/repos/{owner.username}/{synced_repo.name}/sync/linear/projects")
    assert r.status_code == 400


# ── commit-listener hook (gated) ──────────────────────────────────────────────────
class _FakeSession:
    def __init__(self):
        self.info, self.new, self.dirty = {}, [], []


def test_hook_enqueues_when_enabled(monkeypatch):
    from app.core.config import settings
    from app.models.issue import Comment
    from app.services.sync import hooks
    monkeypatch.setattr(settings, "EXTERNAL_TRACKER_SYNC_ENABLED", True, raising=False)
    got = {"i": [], "c": []}
    monkeypatch.setattr(hooks.dispatch, "push_issue", lambda i: got["i"].append(i))
    monkeypatch.setattr(hooks.dispatch, "push_comment", lambda c: got["c"].append(c))

    iid, cid = uuid.uuid4(), uuid.uuid4()
    issue, comment = Issue(), Comment()
    issue.id, comment.id = iid, cid
    s = _FakeSession()
    s.new = [issue, comment]
    hooks._collect(s)
    hooks._emit(s)
    assert got["i"] == [iid] and got["c"] == [cid]


def test_hook_noop_when_disabled(monkeypatch):
    from app.core.config import settings
    from app.services.sync import hooks
    monkeypatch.setattr(settings, "EXTERNAL_TRACKER_SYNC_ENABLED", False, raising=False)
    called = []
    monkeypatch.setattr(hooks.dispatch, "push_issue", lambda i: called.append(i))
    issue = Issue()
    issue.id = uuid.uuid4()
    s = _FakeSession()
    s.new = [issue]
    hooks._collect(s)
    hooks._emit(s)
    assert called == []
