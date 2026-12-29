"""Agent-first P0.2/P0.3 MCP tools: strict name resolution (nothing changes on an unknown name),
label add/remove, create_task binding parent/spec in every mode, version pinning, drafts/stages, and
readable error messages. Transport-mocked with per-route responses — no backend needed."""
import json as _json

import httpx
import pytest

from app import mcp_server as server  # noqa: E402

LABELS = [{"id": "L-bug", "name": "bug"}, {"id": "L-ui", "name": "ui"}, {"id": "L-p0", "name": "p0"}]
MEMBERS = [{"id": "U-alice", "username": "alice"}, {"id": "U-bob", "username": "bob"}]


@pytest.fixture
def api(monkeypatch):
    """Route (METHOD, path-without-/api/v1) → (status, json). Unrouted → 200 {"ok": true}."""
    real_client = httpx.Client
    routes: dict = {}
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        body = _json.loads(request.content) if request.content else None
        calls.append((request.method, path, dict(request.url.params), body))
        status, payload = routes.get((request.method, path), (200, {"ok": True}))
        return httpx.Response(status, json=payload)

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(server.httpx, "Client", factory)
    monkeypatch.setattr(server, "_repo", lambda o, r: ("acme", "app"))

    class Api:
        def on(self, method, path, payload, status=200):
            routes[(method, path)] = (status, payload)

        @property
        def writes(self):
            return [c for c in calls if c[0] in ("POST", "PATCH", "PUT", "DELETE")]

    a = Api()
    a.calls = calls
    a.on("GET", "/repos/acme/app/issues/labels", LABELS)
    a.on("GET", "/repos/acme/app/members", MEMBERS)
    return a


def test_update_issue_unknown_label_changes_nothing(api):
    out = server.update_issue(7, labels=["bug", "nope"], assignees=["alice", "ghost"])
    assert out["error"] is True and out["status"] == 422
    assert "unknown labels: nope" in out["message"] and "unknown assignees: ghost" in out["message"]
    assert api.writes == []   # strict: no PATCH sent


def test_update_issue_sets_full_field_set(api):
    server.update_issue(7, type="bug", labels=["bug", "UI"], assignees=["bob"], priority="high", expected_version=3)
    method, path, _, body = api.writes[-1]
    assert (method, path) == ("PATCH", "/repos/acme/app/issues/7")
    assert body == {"priority": "high", "type": "bug", "label_ids": ["L-bug", "L-ui"],
                    "assignee_ids": ["U-bob"], "expected_version": 3}


def test_update_issue_add_and_remove_labels(api):
    api.on("GET", "/repos/acme/app/issues/7", {"number": 7, "labels": [{"id": "L-bug", "name": "bug"}, {"id": "L-ui", "name": "ui"}]})
    server.update_issue(7, add_labels=["p0"], remove_labels=["ui"])
    assert api.writes[-1][3]["label_ids"] == ["L-bug", "L-p0"]


def test_create_task_rich_mode_applies_type_parent_and_spec(api):
    api.on("POST", "/repos/acme/app/issues", {"id": "I-1", "number": 42, "title": "x"})
    out = server.create_task("Fix it", task_type="bug", labels=["bug"], assignees=["alice"],
                             parent_task_id="9", spec_id="D-1")
    writes = [(m, p) for m, p, *_ in api.writes]
    assert ("POST", "/repos/acme/app/issues") in writes
    create_body = next(b for m, p, _, b in api.writes if p == "/repos/acme/app/issues")
    assert create_body["type"] == "bug" and create_body["assignee_ids"] == ["U-alice"]
    assert ("POST", "/repos/acme/app/issues/42/parent") in writes
    link = next(c for c in api.writes if c[1] == "/repos/acme/app/issues/42/documents/D-1")
    assert link[2] == {"primary": "true"}
    assert "spec_link" in out and "parent" in out


def test_create_task_plain_mode_binds_spec(api):
    api.on("POST", "/repos/acme/app/tasks/create", {"issue_number": 5, "title": "x"})
    server.create_task("Plain", spec_id="D-9")
    assert ("POST", "/repos/acme/app/issues/5/documents/D-9") in [(m, p) for m, p, *_ in api.writes]


def test_create_task_unknown_label_creates_nothing(api):
    out = server.create_task("x", labels=["missing"])
    assert out["error"] is True and "missing" in out["message"]
    assert api.writes == []


def test_link_document_pins_version(api):
    server.link_document_to_issue(3, "D-1", revision_number=2)
    m, p, params, _ = api.writes[-1]
    assert (m, p, params) == ("POST", "/repos/acme/app/issues/3/documents/D-1", {"revision_number": "2"})


def test_drafts_and_stages_routes(api):
    server.update_document("D-1", "# body", draft=True)
    server.publish_document_draft("D-1", summary="why")
    server.discard_document_draft("D-1")
    server.submit_spec_for_review("D-1")
    server.resume_spec_editing("D-1")
    got = [(m, p) for m, p, *_ in api.writes]
    assert got == [
        ("POST", "/repos/acme/app/agent/documents/D-1/revision"),
        ("POST", "/repos/acme/app/documents/D-1/publish"),
        ("DELETE", "/repos/acme/app/documents/D-1/draft"),
        ("POST", "/repos/acme/app/documents/D-1/submit-for-review"),
        ("POST", "/repos/acme/app/documents/D-1/resume-editing"),
    ]
    assert api.writes[0][3]["draft"] is True


def test_validation_errors_become_readable(api):
    api.on("PATCH", "/repos/acme/app/issues/7",
           {"detail": [{"loc": ["body", "state"], "msg": "Input should be 'open' or 'closed'"}]}, status=422)
    out = server.update_issue(7, state="in_progress")
    assert out["error"] is True
    assert out["message"] == "state: Input should be 'open' or 'closed'"
