"""Unit tests for the visual-artifact MCP tools (create/update/get/list_artifact).

Like test_server.py, httpx is mocked at the transport layer; here the mock routes by
method + path so multi-request tools (update_artifact reads before it writes, list_artifacts
filters by a spec's references) can be exercised end to end. No backend or `mcp` needed.
"""

import json as _json
from types import SimpleNamespace

import httpx
import pytest

import server

SPEC = "spec-1"


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    monkeypatch.setattr(server, "DEFAULT_OWNER", "alice")
    monkeypatch.setattr(server, "DEFAULT_REPO", "repo")
    monkeypatch.setattr(server, "API_KEY", "gpc_test")


@pytest.fixture
def api(monkeypatch):
    """Route requests by (METHOD, path) to canned (status, json) responses; record them all."""
    real_client = httpx.Client
    routes: dict = {}
    requests: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        status, body = routes.get((request.method, path), (404, {"detail": f"no route {request.method} {path}"}))
        return httpx.Response(status, json=body)

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(server.httpx, "Client", factory)

    def route(method, path, body=None, status=200):
        routes[(method, path)] = (status, body if body is not None else {"ok": True})

    def body(i):
        return _json.loads(requests[i].content) if requests[i].content else None

    return SimpleNamespace(requests=requests, route=route, body=body)


# ── create_artifact ────────────────────────────────────────────────────────────


def test_create_mermaid_links_to_spec(api):
    api.route("POST", "/repos/alice/repo/documents", {"id": "a1", "artifact_kind": "mermaid"}, 201)
    api.route("POST", f"/repos/alice/repo/documents/{SPEC}/references/a1", {"status": "linked"}, 201)
    out = server.create_artifact("Mermaid", "Checkout flow", "flowchart TD\n  A-->B", spec_doc_id=SPEC)
    assert out["id"] == "a1"
    assert [(r.method, r.url.path) for r in api.requests] == [
        ("POST", "/api/v1/repos/alice/repo/documents"),
        ("POST", f"/api/v1/repos/alice/repo/documents/{SPEC}/references/a1"),
    ]
    assert api.body(0) == {"title": "Checkout flow", "artifact_kind": "mermaid",
                           "content_json": {"source": "flowchart TD\n  A-->B"}}


def test_create_without_content_uses_server_starter(api):
    api.route("POST", "/repos/alice/repo/documents", {"id": "a2"}, 201)
    server.create_artifact("mockup", "Empty mockup")
    assert "content_json" not in api.body(0)
    assert len(api.requests) == 1  # no spec → no reference call


def test_create_rejects_unknown_kind_without_calling_api(api):
    out = server.create_artifact("banana", "x", "y")
    assert "kind must be one of" in out["error"]
    assert api.requests == []


def test_create_excalidraw_accepts_element_list_and_rejects_bad_json(api):
    api.route("POST", "/repos/alice/repo/documents", {"id": "a3"}, 201)
    server.create_artifact("excalidraw", "Arch", _json.dumps([{"type": "rectangle", "id": "r1"}]))
    assert api.body(0)["content_json"] == {"elements": [{"type": "rectangle", "id": "r1"}], "appState": {}, "files": {}}
    out = server.create_artifact("excalidraw", "Arch", "{not json")
    assert "must be JSON" in out["error"]
    assert len(api.requests) == 1


# ── update_artifact ────────────────────────────────────────────────────────────


def test_update_datamodel_keeps_human_layout(api):
    api.route("GET", "/repos/alice/repo/documents/dm1", {
        "id": "dm1", "artifact_kind": "datamodel",
        "current_revision": {"content_json": {"source": "model A { id Int @id }", "layout": {"A": {"x": 10, "y": 20}}}},
    })
    api.route("POST", "/repos/alice/repo/agent/documents/dm1/artifact-revision", {"revision_number": 2})
    out = server.update_artifact("dm1", "model A { id Int @id }\nmodel B { id Int @id }", "add B")
    assert out == {"revision_number": 2}
    assert api.body(1) == {"content_json": {"source": "model A { id Int @id }\nmodel B { id Int @id }",
                                            "layout": {"A": {"x": 10, "y": 20}}}, "summary": "add B"}


def test_update_refuses_markdown_specs(api):
    api.route("GET", "/repos/alice/repo/documents/md1", {"id": "md1", "artifact_kind": "markdown"})
    out = server.update_artifact("md1", "hello")
    assert "update_document" in out["error"]
    assert len(api.requests) == 1  # never writes


def test_update_surfaces_locked_409(api):
    api.route("GET", "/repos/alice/repo/documents/m1", {"id": "m1", "artifact_kind": "mermaid"})
    api.route("POST", "/repos/alice/repo/agent/documents/m1/artifact-revision",
              {"detail": "Document is locked; revise it after it is unlocked."}, 409)
    out = server.update_artifact("m1", "flowchart LR\n  A-->B")
    assert out["error"] is True and out["status"] == 409 and "locked" in out["detail"]


def test_update_surfaces_missing_document(api):
    out = server.update_artifact("nope", "x")  # GET → 404 from the router
    assert out["error"] is True and out["status"] == 404
    assert len(api.requests) == 1


# ── get_artifact / list_artifacts ─────────────────────────────────────────────


def test_get_returns_content_for_each_kind(api):
    api.route("GET", "/repos/alice/repo/documents/mk1", {
        "id": "mk1", "title": "Checkout", "artifact_kind": "mockup", "is_locked": True,
        "current_revision": {"revision_number": 3, "content_json": {"html": "<h1>Hi</h1>"}},
    })
    api.route("GET", "/repos/alice/repo/documents/ex1", {
        "id": "ex1", "title": "Arch", "artifact_kind": "excalidraw",
        "current_revision": {"revision_number": 1, "content_json": {"elements": [{"id": "e"}], "appState": {"x": 1}}},
    })
    mk = server.get_artifact("mk1")
    assert mk == {"id": "mk1", "title": "Checkout", "artifact_kind": "mockup", "revision_number": 3,
                  "content": "<h1>Hi</h1>", "is_locked": True}
    assert _json.loads(server.get_artifact("ex1")["content"]) == {"elements": [{"id": "e"}]}


def test_list_filters_by_kind_and_spec(api):
    api.route("GET", "/repos/alice/repo/documents", {"documents": [
        {"id": "a1", "title": "Flow", "artifact_kind": "mermaid", "updated_at": "t1"},
        {"id": "a2", "title": "Other", "artifact_kind": "mermaid", "updated_at": "t2"},
    ]})
    api.route("GET", f"/repos/alice/repo/documents/{SPEC}/references", [{"id": "a1"}])
    out = server.list_artifacts("mermaid", spec_doc_id=SPEC)
    assert out == [{"id": "a1", "title": "Flow", "artifact_kind": "mermaid", "updated_at": "t1"}]
    assert api.requests[0].url.params["kind"] == "mermaid"
    every = server.list_artifacts()
    assert api.requests[-1].url.params["kind"] == "mermaid,datamodel,mockup,excalidraw"
    assert len(every) == 2


def test_list_surfaces_api_errors(api):
    api.route("GET", "/repos/alice/repo/documents", {"detail": "Unknown artifact kind 'x'"}, 422)
    out = server.list_artifacts("x")
    assert out["status"] == 422
