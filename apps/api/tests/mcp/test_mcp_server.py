"""Unit tests for the GPM MCP server's HTTP wrapper.

These exercise the wrapper logic directly — auth-header selection, path/method/query
construction, request-body serialization, and response handling — by mocking httpx at
the transport layer (``httpx.MockTransport``) and capturing the outgoing request. No
running backend, no ``mcp`` package, and no network are required (see ``conftest.py``).

The most important case is ``test_gpc_key_uses_x_api_key_header``: the backend only
recognizes agent API keys (``gpc_…``) via the ``X-API-Key`` header. Sending such a key
as ``Authorization: Bearer`` makes the backend try to JWT-decode it and 401.
"""

import json as _json
from types import SimpleNamespace

import httpx
import pytest

from app import mcp_server as server  # noqa: E402


# ── transport mock ─────────────────────────────────────────────────────────────


@pytest.fixture
def api(monkeypatch):
    """Patch server.httpx.Client to route through a MockTransport that records every
    outgoing request and returns a programmable response (or raises a transport error).

    Returns a namespace with:
      .requests       captured httpx.Request list (assert headers/url/method/content)
      .respond(...)    set the canned response (status + json or text)
      .fail(exc)       make the next request raise a transport error
    """
    real_client = httpx.Client
    state = SimpleNamespace(response=httpx.Response(200, json={"ok": True}), error=None)
    requests: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if state.error is not None:
            raise state.error
        return state.response

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(server.httpx, "Client", factory)

    def respond(status=200, *, json=None, text=None):
        if text is not None:
            state.response = httpx.Response(status, text=text)
        else:
            state.response = httpx.Response(status, json=json if json is not None else {"ok": True})

    def fail(exc):
        state.error = exc

    return SimpleNamespace(requests=requests, respond=respond, fail=fail)


@pytest.fixture(autouse=True)
def _repo_defaults(monkeypatch):
    """Most tools need owner/repo. Default them so individual tests stay terse;
    tests that exercise the 'required' path clear them explicitly."""
    monkeypatch.setattr(server, "DEFAULT_OWNER", "alice")
    monkeypatch.setattr(server, "DEFAULT_REPO", "repo")
    monkeypatch.setattr(server, "API_KEY", "gpc_default")


def _body(request: httpx.Request):
    """Decode a captured request's JSON body, or None when there was no body."""
    if not request.content:
        return None
    return _json.loads(request.content)


# ── auth header selection (the regression this suite locks in) ──────────────────


def test_gpc_key_uses_x_api_key_header(api, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "gpc_secret123")
    server.list_ready_work(owner="alice", repo="repo")

    req = api.requests[0]
    assert req.headers["x-api-key"] == "gpc_secret123"
    assert "authorization" not in req.headers


def test_jwt_key_uses_authorization_bearer(api, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "eyJhbGciOiJIUzI1NiJ9.payload.sig")
    server.list_ready_work(owner="alice", repo="repo")

    req = api.requests[0]
    assert req.headers["authorization"] == "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
    assert "x-api-key" not in req.headers


def test_no_key_sends_no_auth_header(api, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "")
    server.list_ready_work(owner="alice", repo="repo")

    req = api.requests[0]
    assert "x-api-key" not in req.headers
    assert "authorization" not in req.headers


# ── artifact upload address (local storage mode) ───────────────────────────────
#
# In local-storage mode the API's init response carries ``upload_url`` already starting with
# ``/api/v1``. The client used to add ``/api/v1`` a second time, so every upload was a 404.


def test_upload_uses_local_path_as_given_without_doubling_api_prefix(api, monkeypatch):
    monkeypatch.setattr(server, "API_URL", "http://localhost:4000")
    sent = "/api/v1/repos/alice/demo-project/assets/633a51a9/upload-local"

    assert server._put_file(sent, False, b"hello world", "text/plain") is None

    req = api.requests[0]
    assert req.method == "PUT"
    assert str(req.url) == f"http://localhost:4000{sent}"
    assert "/api/v1/api/v1" not in str(req.url)
    assert req.headers["x-api-key"] == "gpc_default"          # the local driver needs the agent's credential
    assert req.content == b"hello world"


def test_upload_adds_api_prefix_when_the_path_lacks_it(api, monkeypatch):
    monkeypatch.setattr(server, "API_URL", "http://localhost:4000")

    assert server._put_file("/repos/alice/demo-project/assets/1/upload-local", False, b"x", "text/plain") is None

    assert str(api.requests[0].url) == "http://localhost:4000/api/v1/repos/alice/demo-project/assets/1/upload-local"


def test_upload_presigned_link_is_used_as_given_with_no_credential(api):
    link = "https://bucket.s3.amazonaws.com/key?X-Amz-Signature=abc"

    assert server._put_file(link, True, b"x", "application/zip") is None

    req = api.requests[0]
    assert str(req.url) == link
    assert "x-api-key" not in req.headers and "authorization" not in req.headers


def test_upload_reports_a_failed_put(api):
    api.respond(404, json={"detail": "Not Found"})

    err = server._put_file("/api/v1/repos/a/b/assets/1/upload-local", False, b"x", "text/plain")

    assert err is not None and "404" in err


# ── path / method / query construction ──────────────────────────────────────────


def test_list_ready_work_path(api):
    server.list_ready_work(owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/tasks/queue"


def test_get_issue_context_passes_issue_number_query(api):
    server.get_issue_context(issue_number=7, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/context"
    assert req.url.params["issue_number"] == "7"


def test_query_project_data_path_and_body(api):
    server.query_project_data(question="how many comments did ana leave?", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/kb/ask"
    assert _body(req) == {"question": "how many comments did ana leave?"}


def test_graph_impact_by_issue_path_and_params(api):
    server.graph_impact(issue_number=42, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/impact"
    assert req.url.params["issue_number"] == "42"


def test_graph_coverage_path(api):
    server.graph_coverage(owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/coverage"


def test_graph_hotspots_top_n_query(api):
    server.graph_hotspots(top_n=5, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.url.path == "/api/v1/repos/alice/repo/graph/hotspots"
    assert req.url.params["top_n"] == "5"


def test_graph_dedup_path_and_params(api):
    server.graph_dedup(min_docs=3, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/dedup"
    assert req.url.params["min_docs"] == "3"


def test_graph_conflicts_path_and_params(api):
    server.graph_conflicts(min_docs=3, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/conflicts"
    assert req.url.params["min_docs"] == "3"


def test_graph_conflict_resolve_path_and_body(api):
    server.graph_conflict_resolve(term_id="ws_x:term:order", canonical_definition="A confirmed purchase.",
                                  label="Order", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/conflicts/resolve"
    body = _body(req)
    assert body["term_id"] == "ws_x:term:order"
    assert body["canonical_definition"] == "A confirmed purchase."


def test_graph_ask_path_and_body(api):
    server.graph_ask(question="why does auth exist?", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/ask"
    assert _body(req) == {"question": "why does auth exist?"}


def test_graph_dedup_merge_path_and_body(api):
    server.graph_dedup_merge(from_id="ws_x:term:oms", into_id="ws_x:term:order-management-system",
                             canonical="Order Management System", from_label="OMS",
                             owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/graph/dedup/merge"
    body = _body(req)
    assert body["from_id"] == "ws_x:term:oms"
    assert body["into_id"] == "ws_x:term:order-management-system"
    assert body["canonical"] == "Order Management System"


def test_close_work_puts_reason_in_query_not_body(api):
    server.close_work(bead_id="bd-1", reason="all done", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/tasks/bd-1/close"
    assert req.url.params["reason"] == "all done"
    assert _body(req) is None  # close_work sends no JSON body


def test_update_section_status_uses_patch(api):
    server.update_section_status(
        section_id="sec-1", status="implemented",
        linked_pr_url="https://example.com/pr/1", owner="alice", repo="repo",
    )
    req = api.requests[0]
    assert req.method == "PATCH"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/sections/sec-1/status"
    assert _body(req) == {"status": "implemented", "linked_pr_url": "https://example.com/pr/1"}


def test_save_carryover_path_and_body(api):
    server.save_carryover(issue_number=42, summary="did X; decided Y", next_steps="do Z",
                          owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/issues/42/carryover"
    assert _body(req) == {"summary": "did X; decided Y", "next_steps": "do Z"}


def test_save_carryover_omits_empty_next_steps(api):
    server.save_carryover(issue_number=42, summary="s", owner="alice", repo="repo")
    assert "next_steps" not in _body(api.requests[0])  # "" -> None -> dropped


def test_set_parent_path_and_body(api):
    server.set_parent(issue_number=5, parent_issue_number=10, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/issues/5/parent"
    assert _body(req) == {"parent_issue_number": 10}


def test_set_parent_detach_omits_zero(api):
    server.set_parent(issue_number=5, parent_issue_number=0, owner="alice", repo="repo")
    # 0 -> None -> dropped, so the server applies its default (detach to top-level).
    assert "parent_issue_number" not in _body(api.requests[0])


def test_list_folders_path(api):
    server.list_folders(owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/folders"


def test_create_folder_path_and_body(api):
    server.create_folder(name="Cross-session context", parent_folder_id="fld-1",
                         owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/folders"
    assert _body(req) == {"name": "Cross-session context", "parent_id": "fld-1"}


def test_create_folder_top_level_omits_parent(api):
    server.create_folder(name="Top", owner="alice", repo="repo")
    body = _body(api.requests[0])
    assert body == {"name": "Top"}  # parent_id "" -> None -> dropped (top-level)


def test_move_document_path_and_body(api):
    server.move_document(doc_id="doc-1", folder_id="fld-2", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    # agent-facing endpoint (folder-only) so the agent key is accepted, unlike the human doc PATCH.
    assert req.url.path == "/api/v1/repos/alice/repo/agent/documents/doc-1/folder"
    assert _body(req) == {"folder_id": "fld-2"}


def test_create_document_with_folder(api):
    server.create_document(title="Spec", content="body", folder_id="fld-3",
                           owner="alice", repo="repo")
    assert _body(api.requests[0])["folder_id"] == "fld-3"


def test_create_document_without_folder_omits_it(api):
    server.create_document(title="Spec", owner="alice", repo="repo")
    assert "folder_id" not in _body(api.requests[0])  # "" -> None -> dropped (repo root)


def test_create_spec_section_path_and_body(api):
    server.create_spec_section(
        doc_id="doc-1", title="Data model", content="add cols", position=2,
        assigned_agent="bot", owner="alice", repo="repo",
    )
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/documents/doc-1/sections"
    assert _body(req) == {
        "title": "Data model", "content": "add cols", "position": 2, "assigned_agent": "bot",
    }


def test_create_spec_section_omits_empty_assigned_agent(api):
    server.create_spec_section(doc_id="doc-1", title="X", owner="alice", repo="repo")
    # assigned_agent "" -> None -> dropped by _request, so the backend applies its default.
    assert "assigned_agent" not in _body(api.requests[0])


def test_create_acceptance_criterion_path_and_body(api):
    server.create_acceptance_criterion(
        section_id="sec-1", description="does the thing", category="security", position=1,
        verification_method="automated:tests/test_x.py", owner="alice", repo="repo",
    )
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/sections/sec-1/acceptance-criteria"
    assert _body(req) == {
        "description": "does the thing", "category": "security", "position": 1,
        "verification_method": "automated:tests/test_x.py",
    }


def test_create_acceptance_criterion_defaults(api):
    server.create_acceptance_criterion(section_id="sec-1", description="d", owner="alice", repo="repo")
    body = _body(api.requests[0])
    assert body["category"] == "functional"          # default
    assert "verification_method" not in body          # "" -> None -> dropped (manual default)


def test_delete_acceptance_criterion_path_and_method(api):
    api.respond(204)
    result = server.delete_acceptance_criterion(section_id="sec-1", ac_id="ac-9", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "DELETE"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/sections/sec-1/acceptance-criteria/ac-9"
    assert _body(req) is None            # DELETE carries no body
    assert result == {"ok": True}        # 204 -> ok


def test_update_document_builds_revision_body(api):
    api.respond(201, json={"revision_number": 2})
    server.update_document(doc_id="doc-1", content="line1\nline2", summary="tidy up",
                           owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/documents/doc-1/revision"
    body = _body(req)
    assert body["content_text"] == "line1\nline2"
    assert body["summary"] == "tidy up"
    # content_json/html are derived from the text so the stored revision renders in the editor.
    assert body["content_json"]["type"] == "doc"
    assert "<p>line1</p><p>line2</p>" == body["content_html"]


def test_update_document_omits_empty_summary(api):
    api.respond(201, json={"revision_number": 2})
    server.update_document(doc_id="doc-1", content="body", owner="alice", repo="repo")
    assert "summary" not in _body(api.requests[0])   # "" -> None -> dropped


# ── request body serialization ──────────────────────────────────────────────────


def test_claim_issue_body_and_query(api):
    server.claim_issue(
        issue_number=5, agent_name="bot", session_id="sess-1", owner="alice", repo="repo",
    )
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/agent/claim-issue"
    assert req.url.params["issue_number"] == "5"
    assert _body(req) == {"agent_name": "bot", "session_id": "sess-1"}


def test_claim_issue_drops_none_valued_fields(api):
    # agent_name/session_id default to "" → "" or None → None → dropped from the body.
    server.claim_issue(issue_number=5, owner="alice", repo="repo")
    req = api.requests[0]
    assert _body(req) == {}  # both optional fields omitted, not sent as null


def test_assemble_context_body(api):
    server.assemble_context(query="how does auth work", budget_tokens=1234, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/context/assemble"
    assert _body(req) == {"query": "how does auth work", "budget_tokens": 1234}


def test_get_prior_directions_path_and_params(api):
    server.get_prior_directions(owner="alice", repo="repo", min_occurrences=2, limit=10)
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/context/directions"
    assert req.url.params["subtypes"] == "steer,interrupt"
    assert req.url.params["min_occurrences"] == "2"
    assert req.url.params["limit"] == "10"
    # since_days defaults to 0 → omitted (server default = all history).
    assert "since_days" not in req.url.params


def test_get_prior_directions_includes_since_days_when_set(api):
    server.get_prior_directions(owner="alice", repo="repo", since_days=7)
    req = api.requests[0]
    assert req.url.params["since_days"] == "7"


def test_promote_direction_path_and_body(api):
    server.promote_direction(text="run the tests", scope="workspace", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/context/directions/promote"
    assert _body(req) == {"text": "run the tests", "scope": "workspace"}  # empty title dropped


def test_promote_direction_includes_title_when_set(api):
    server.promote_direction(text="x", title="My rule", owner="alice", repo="repo")
    assert _body(api.requests[0])["title"] == "My rule"


def test_update_ac_drops_missing_evidence(api):
    # No evidence → "" or None → None → dropped; backend then returns its own 422.
    server.update_acceptance_criterion(
        bead_id="bd-1", ac_id="ac-1", status="met", owner="alice", repo="repo",
    )
    req = api.requests[0]
    assert req.url.params["bead_id"] == "bd-1"
    assert _body(req) == {"ac_id": "ac-1", "status": "met"}


def test_report_blocker_body_and_query(api):
    server.report_blocker(issue_number=3, reason="spec contradicts itself", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.url.path == "/api/v1/repos/alice/repo/agent/report-blocker"
    assert req.url.params["issue_number"] == "3"
    assert _body(req) == {"reason": "spec contradicts itself"}


# ── response handling ───────────────────────────────────────────────────────────


def test_success_json_returned_verbatim(api):
    api.respond(200, json={"items": [1, 2, 3]})
    result = server.list_ready_work(owner="alice", repo="repo")
    assert result == {"items": [1, 2, 3]}


def test_error_status_surfaces_detail(api):
    api.respond(422, json={"detail": "Evidence is required when setting status to 'met'"})
    result = server.update_acceptance_criterion(
        bead_id="bd-1", ac_id="ac-1", status="met", owner="alice", repo="repo",
    )
    assert result == {
        "error": True,
        "status": 422,
        "detail": "Evidence is required when setting status to 'met'",
        # agent-first P0.3: a readable one-line message rides alongside the raw detail.
        "message": "Evidence is required when setting status to 'met'",
    }


def test_error_non_json_falls_back_to_text(api):
    api.respond(500, text="Internal Server Error")
    result = server.list_ready_work(owner="alice", repo="repo")
    assert result["error"] is True
    assert result["status"] == 500
    assert result["detail"] == "Internal Server Error"


def test_204_returns_ok(api):
    api.respond(204)
    result = server.close_work(bead_id="bd-1", owner="alice", repo="repo")
    assert result == {"ok": True}


def test_transport_error_is_caught(api):
    api.fail(httpx.ConnectError("connection refused"))
    result = server.list_ready_work(owner="alice", repo="repo")
    assert result["error"] is True
    assert result["status"] is None
    assert "Could not reach API" in result["detail"]


# ── owner/repo resolution ───────────────────────────────────────────────────────


def test_owner_repo_default_from_env(api):
    # _repo_defaults set DEFAULT_OWNER/REPO; calling with no args should use them.
    server.list_ready_work()
    req = api.requests[0]
    assert req.url.path == "/api/v1/repos/alice/repo/tasks/queue"


def test_explicit_owner_repo_override_defaults(api):
    server.list_ready_work(owner="bob", repo="other")
    req = api.requests[0]
    assert req.url.path == "/api/v1/repos/bob/other/tasks/queue"


def test_missing_owner_repo_raises(api, monkeypatch):
    monkeypatch.setattr(server, "DEFAULT_OWNER", "")
    monkeypatch.setattr(server, "DEFAULT_REPO", "")
    with pytest.raises(ValueError, match="owner and repo are required"):
        server.list_ready_work()
    assert api.requests == []  # never reached the HTTP layer


# ── new agent-surface tools (atlas #122/#123/#124) ───────────────────────────

def test_list_ready_work_passes_filters(api):
    server.list_ready_work(owner="alice", repo="repo", release="v1.0", priority="high", type="bug")
    req = api.requests[0]
    assert req.url.path == "/api/v1/repos/alice/repo/tasks/queue"
    assert req.url.params["release"] == "v1.0"
    assert req.url.params["priority"] == "high"
    assert req.url.params["type"] == "bug"


def test_list_ready_work_omits_empty_filters(api):
    server.list_ready_work(owner="alice", repo="repo")
    req = api.requests[0]
    assert "release" not in req.url.params and "priority" not in req.url.params


def test_update_issue_patches_nonempty_fields(api):
    server.update_issue(issue_number=7, state="in_progress", priority="high",
                        owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "PATCH"
    assert req.url.path == "/api/v1/repos/alice/repo/issues/7"
    body = _body(req)
    assert body == {"state": "in_progress", "priority": "high"}  # empty title/body dropped


def test_add_comment_posts_body(api):
    server.add_comment(issue_number=7, body="progress note", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/issues/7/comments"
    assert _body(req) == {"body": "progress note"}


def test_open_run_posts_session(api):
    server.open_run(session_id="sess-1", agent_name="claude", owner="alice", repo="repo",
                    issue_number=7)
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/runs/open"
    body = _body(req)
    assert body["session_id"] == "sess-1" and body["issue_number"] == 7
    assert body["owner"] == "alice" and body["repo"] == "repo"


def test_heartbeat_run_path(api):
    server.heartbeat_run(run_id="run-9")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/runs/run-9/heartbeat"


def test_close_run_posts_status(api):
    server.close_run(run_id="run-9", status="failed", outcome="tests red")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/runs/run-9/close"
    assert _body(req) == {"status": "failed", "outcome": "tests red"}


# ── issue query + dependency edges (atlas #126/#127) ─────────────────────────

def test_list_issues_builds_filter_query(api):
    server.list_issues(state="open", labels="bug,ui", release="v1", search="login",
                       limit=10, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/issues"
    assert req.url.params["state"] == "open"
    assert req.url.params.get_list("labels") == ["bug", "ui"]
    assert req.url.params["release"] == "v1"
    assert req.url.params["search"] == "login"
    assert req.url.params["limit"] == "10"


def test_get_issue_path(api):
    server.get_issue(issue_number=42, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/issues/42"


def test_add_dependency_posts_depends_on(api):
    server.add_dependency(issue_number=7, depends_on="5", owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/tasks/7/dependency"
    assert _body(req) == {"depends_on": "5"}


# ── code index (atlas #130) ──────────────────────────────────────────────────

def test_search_code_query(api):
    server.search_code(query="auth login", limit=5, owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/code-index/search"
    assert req.url.params["q"] == "auth login"
    assert req.url.params["limit"] == "5"


def test_reindex_code_posts(api):
    server.reindex_code(owner="alice", repo="repo")
    req = api.requests[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/code-index/reindex"


# ── proposals: governance tools (atlas #361) ─────────────────────────────────

def test_create_proposal_resolves_repo_then_posts(api):
    api.respond(json={"id": "repo-uuid-1"})   # both the repo-GET and the POST return this
    server.create_proposal(
        kind="decomposition_plan",
        payload={"parent_issue_number": 5, "stories": [{"title": "A"}]},
        rationale="split it",
        owner="alice", repo="repo",
    )
    assert len(api.requests) == 2
    # 1) resolve owner/repo -> repository_id
    assert api.requests[0].method == "GET"
    assert api.requests[0].url.path == "/api/v1/repos/alice/repo"
    # 2) create the proposal with the resolved repository_id
    post = api.requests[1]
    assert post.method == "POST"
    assert post.url.path == "/api/v1/proposals"
    body = _body(post)
    assert body["kind"] == "decomposition_plan"
    assert body["repository_id"] == "repo-uuid-1"
    assert body["rationale"] == "split it"
    assert body["payload"] == {"parent_issue_number": 5, "stories": [{"title": "A"}]}


def test_create_proposal_short_circuits_on_repo_error(api):
    api.respond(status=404, json={"detail": "Repository not found"})
    result = server.create_proposal(kind="roadmap_order", owner="alice", repo="repo")
    assert len(api.requests) == 1          # only the repo GET; no proposal POST
    assert result["error"] is True and result["status"] == 404


def test_list_proposals_sends_repo_and_filters(api):
    api.respond(json={"id": "repo-uuid-1"})
    server.list_proposals(status="pending", kind="decomposition_plan", limit=10,
                          owner="alice", repo="repo")
    assert len(api.requests) == 2
    get = api.requests[1]
    assert get.method == "GET"
    assert get.url.path == "/api/v1/proposals"
    assert get.url.params["repository_id"] == "repo-uuid-1"
    assert get.url.params["status"] == "pending"
    assert get.url.params["kind"] == "decomposition_plan"
    assert get.url.params["limit"] == "10"


def test_decide_proposal_posts_decision(api):
    server.decide_proposal("prop-1", "accepted", reason="looks right")
    assert len(api.requests) == 1          # decide is by id; no repo resolution
    post = api.requests[0]
    assert post.method == "POST"
    assert post.url.path == "/api/v1/proposals/prop-1/decide"
    assert _body(post) == {"decision": "accepted", "reason": "looks right"}


# ── inbound guard (hosted streamable-http) ─────────────────────────────────────

import asyncio


async def _fake_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _drive(guard, *, headers=None, path="/mcp", scope_type="http"):
    """Drive one ASGI request through the guard; return the response status (200 = passed through)."""
    sent: list = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        sent.append(m)

    scope = {"type": scope_type, "path": path,
             "headers": [(k.encode(), v.encode()) for k, v in (headers or {}).items()]}
    asyncio.run(guard(scope, receive, send))
    return next((m["status"] for m in sent if m.get("type") == "http.response.start"), None)


def test_guard_rejects_missing_credential():
    assert _drive(server.InboundGuard(_fake_app), headers={}) == 401


def test_guard_allows_x_api_key():
    assert _drive(server.InboundGuard(_fake_app), headers={"x-api-key": "gpc_abc"}) == 200


def test_guard_allows_authorization():
    assert _drive(server.InboundGuard(_fake_app), headers={"authorization": "Bearer xyz"}) == 200


def test_guard_passes_non_mcp_path_without_credential():
    assert _drive(server.InboundGuard(_fake_app), headers={}, path="/health") == 200


def test_guard_passes_non_http_scope():
    assert _drive(server.InboundGuard(_fake_app), scope_type="lifespan", path="") == 200


def test_guard_shared_token_gate():
    g = server.InboundGuard(_fake_app, shared_token="s3cret")
    assert _drive(g, headers={"x-api-key": "gpc_abc"}) == 401                              # no token
    assert _drive(g, headers={"x-api-key": "gpc_abc", "x-mcp-token": "s3cret"}) == 200      # token ok


def test_guard_rate_limits_per_credential():
    g = server.InboundGuard(_fake_app, rpm=2)
    h = {"x-api-key": "gpc_key"}
    assert _drive(g, headers=h) == 200
    assert _drive(g, headers=h) == 200
    assert _drive(g, headers=h) == 429                                    # 3rd within the window
    assert _drive(g, headers={"x-api-key": "other"}) == 200               # a different key is independent


def test_hosted_sse_is_guarded_on_every_path(monkeypatch):
    # SSE used to run bare (no guard) with DNS-rebinding protection off — an open relay.
    monkeypatch.setattr(server.mcp, "sse_app", lambda: _fake_app, raising=False)
    app = server._hosted_app("sse")
    assert isinstance(app, server.InboundGuard)
    for path in ("/sse", "/messages/"):
        assert _drive(app, headers={}, path=path) == 401
        assert _drive(app, headers={"x-api-key": "gpc_abc"}, path=path) == 200


def test_hosted_streamable_http_is_guarded(monkeypatch):
    monkeypatch.setattr(server.mcp, "streamable_http_app", lambda: _fake_app, raising=False)
    app = server._hosted_app("streamable-http")
    assert _drive(app, headers={}, path="/mcp") == 401
    assert _drive(app, headers={"x-api-key": "gpc_abc"}, path="/mcp") == 200


def test_hosted_app_rejects_stdio():
    with pytest.raises(ValueError):
        server._hosted_app("stdio")


# ── document comment threads ───────────────────────────────────────────────────


def test_list_document_comments_defaults_to_open_threads(api):
    server.list_document_comments("d1")
    req = api.requests[-1]
    assert req.method == "GET"
    assert req.url.path == "/api/v1/repos/alice/repo/documents/d1/comments"
    assert req.url.params["open_only"] == "true"


def test_list_document_comments_all_on_workspace_doc(api):
    server.list_document_comments("d1", open_only=False, workspace="acme")
    req = api.requests[-1]
    assert req.url.path == "/api/v1/workspaces/acme/documents/d1/comments"
    assert "open_only" not in req.url.params


def test_set_document_stage_repo_and_workspace(api):
    server.set_document_stage("d1", "legal")
    req = api.requests[-1]
    assert req.method == "PUT"
    assert req.url.path == "/api/v1/repos/alice/repo/documents/d1/stage"
    assert _body(req) == {"stage_key": "legal"}
    server.set_document_stage("d1", "legal", workspace="acme")
    req = api.requests[-1]
    assert req.url.path == "/api/v1/workspaces/acme/documents/d1/stage"
    assert _body(req) == {"stage_key": "legal"}


def test_set_version_label_repo_and_workspace(api):
    server.set_version_label("d1", "qa", 3)
    req = api.requests[-1]
    assert req.method == "PUT"
    assert req.url.path == "/api/v1/repos/alice/repo/documents/d1/labels/qa"
    assert _body(req) == {"revision_number": 3}
    server.set_version_label("d1", "qa", 3, workspace="acme")
    req = api.requests[-1]
    assert req.url.path == "/api/v1/workspaces/acme/documents/d1/labels/qa"
    assert _body(req) == {"revision_number": 3}


def test_remove_version_label_and_read_at_label_on_workspace_doc(api):
    server.remove_version_label("d1", "qa")
    assert (api.requests[-1].method, api.requests[-1].url.path) == ("DELETE", "/api/v1/repos/alice/repo/documents/d1/labels/qa")
    server.remove_version_label("d1", "qa", workspace="acme")
    assert (api.requests[-1].method, api.requests[-1].url.path) == ("DELETE", "/api/v1/workspaces/acme/documents/d1/labels/qa")
    server.get_document_at_label("d1", "production")
    assert (api.requests[-1].method, api.requests[-1].url.path) == ("GET", "/api/v1/repos/alice/repo/documents/d1/at/production")
    server.get_document_at_label("d1", "production", workspace="acme")
    assert (api.requests[-1].method, api.requests[-1].url.path) == ("GET", "/api/v1/workspaces/acme/documents/d1/at/production")


def test_add_document_comment_replies_in_thread(api):
    server.add_document_comment("d1", "Fixed in section 2", parent_comment_id="c9")
    req = api.requests[-1]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/repos/alice/repo/documents/d1/comments"
    assert _body(req) == {"body": "Fixed in section 2", "parent_comment_id": "c9"}


def test_add_document_comment_workspace_new_thread(api):
    server.add_document_comment("d1", "Question", section_ref="s-2", workspace="acme")
    req = api.requests[-1]
    assert req.url.path == "/api/v1/workspaces/acme/documents/d1/comments"
    assert _body(req) == {"body": "Question", "section_ref": "s-2"}


def test_add_document_comment_requires_body(api):
    with pytest.raises(ValueError):
        server.add_document_comment("d1", "   ")
    assert api.requests == []


def test_resolve_document_comment_sets_state_not_toggle(api):
    server.resolve_document_comment("d1", "c9")
    req = api.requests[-1]
    assert req.method == "PATCH"
    assert req.url.path == "/api/v1/repos/alice/repo/documents/d1/comments/c9/resolve"
    assert req.url.params["resolved"] == "true"
    server.resolve_document_comment("d1", "c9", resolved=False, workspace="acme")
    req = api.requests[-1]
    assert req.url.path == "/api/v1/workspaces/acme/documents/d1/comments/c9/resolve"
    assert req.url.params["resolved"] == "false"


# ── tools run on worker threads ────────────────────────────────────────────────


def test_sync_tool_is_registered_as_a_thread_running_coroutine(monkeypatch):
    import inspect
    import threading

    registered = []
    monkeypatch.setattr(server, "_register_tool", lambda *a, **k: registered.append)

    def sample(x: int, y: str = "b") -> dict:
        """doc"""
        return {"x": x, "y": y, "thread": threading.get_ident()}

    assert server._tool()(sample) is sample                       # direct callers keep the plain function
    (wrapper,) = registered
    assert inspect.iscoroutinefunction(wrapper)
    assert wrapper.__name__ == "sample" and wrapper.__doc__ == "doc"
    assert list(inspect.signature(wrapper).parameters) == ["x", "y"]   # the SDK builds the schema from this
    out = asyncio.run(wrapper(1, y="z"))
    assert out["x"] == 1 and out["y"] == "z"
    assert out["thread"] != threading.get_ident()                 # ran off the event loop's thread


def test_async_tool_is_registered_as_is(monkeypatch):
    registered = []
    monkeypatch.setattr(server, "_register_tool", lambda *a, **k: registered.append)

    async def native():
        return 1

    assert server._tool()(native) is native
    assert registered == [native]


# ── batch review ────────────────────────────────────────────────────────────────


def _cmt(id, batch=None, parent=None, created="2026-12-01", **extra):
    return {"id": id, "batch_id": batch, "parent_comment_id": parent, "created_at": created,
            "author_username": "pm", "resolved": False, "pending": False, "body": id, **extra}


def test_get_document_review_returns_latest_batch_with_replies(api):
    api.respond(json=[
        _cmt("old", batch="b1", created="2026-11-01"),
        _cmt("a", batch="b2", created="2026-12-01", anchor_text="the login flow"),
        _cmt("b", batch="b2", created="2026-12-01", resolved=True),
        _cmt("reply", parent="a", created="2026-12-02", author_username="agent"),
        _cmt("loose"),                              # posted on its own, not in any batch
    ])
    out = server.get_document_review("d1")
    req = api.requests[-1]
    assert req.method == "GET" and req.url.path == "/api/v1/repos/alice/repo/documents/d1/comments"
    assert "open_only" not in req.url.params        # resolved threads in the batch still count
    assert out["batch_id"] == "b2" and out["open"] == 1 and out["reviewer"] == "pm"
    assert [t["id"] for t in out["threads"]] == ["a", "b"]
    assert [r["id"] for r in out["threads"][0]["replies"]] == ["reply"]
    assert [b["batch_id"] for b in out["other_batches"]] == ["b1"]


def test_get_document_review_by_id_on_workspace_doc(api):
    api.respond(json=[_cmt("old", batch="b1", created="2026-11-01"), _cmt("a", batch="b2")])
    out = server.get_document_review("d1", batch_id="b1", workspace="acme")
    assert api.requests[-1].url.path == "/api/v1/workspaces/acme/documents/d1/comments"
    assert out["batch_id"] == "b1" and [t["id"] for t in out["threads"]] == ["old"]
    with pytest.raises(ValueError):
        server.get_document_review("d1", batch_id="nope", workspace="acme")


def test_get_document_review_when_nothing_submitted(api):
    api.respond(json=[_cmt("loose")])
    out = server.get_document_review("d1")
    assert out["batch_id"] is None and out["threads"] == []


def test_get_document_review_orders_batches_by_submission_not_drafting(api):
    # b1's comment was drafted last but b2 was SUBMITTED last: b2 is the latest review.
    api.respond(json=[
        _cmt("x", batch="b1", created="2026-12-05", submitted_at="2026-12-05T10:00:00+00:00"),
        _cmt("y", batch="b2", created="2026-12-01", submitted_at="2026-12-06T09:00:00+00:00"),
    ])
    out = server.get_document_review("d1")
    assert out["batch_id"] == "b2" and out["submitted_at"] == "2026-12-06T09:00:00+00:00"


def _feed(monkeypatch, *snapshots):
    """Make each poll of the document's comments return the next snapshot (the last one repeats)."""
    calls = []
    seq = list(snapshots)

    def fake(doc_id, workspace, owner, repo):
        calls.append((doc_id, workspace))
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr(server, "_document_comments", fake)
    monkeypatch.setattr(server, "WAIT_POLL_SECONDS", 0.01)
    return calls


def test_wait_for_document_review_returns_the_new_batch(monkeypatch):
    old = _cmt("a", batch="b1", submitted_at="2026-12-01T00:00:00+00:00")
    new = _cmt("n", batch="b2", created="2026-11-20", submitted_at="2026-12-20T00:00:00+00:00")
    calls = _feed(monkeypatch, [old], [old], [old, new])
    out = asyncio.run(server.wait_for_document_review("d1", timeout_seconds=5))
    assert out["batch_id"] == "b2" and [t["id"] for t in out["threads"]] == ["n"]
    assert len(calls) == 3


def test_wait_for_document_review_times_out_with_a_resume_token(monkeypatch):
    old = _cmt("a", batch="b1", submitted_at="2026-12-01T00:00:00+00:00")
    _feed(monkeypatch, [old])
    out = asyncio.run(server.wait_for_document_review("d1", timeout_seconds=1))
    assert out == {"batch_id": None, "waiting": True, "after_batch_id": "b1", "note": out["note"]}


def test_wait_for_document_review_stays_under_the_client_tool_timeout(monkeypatch):
    # Claude Code cuts a remote MCP tool call off after ~5 idle minutes; a longer wait reads as a failure.
    assert server.WAIT_MAX_SECONDS < 300
    # …and a bigger timeout_seconds is held to the cap.
    import time
    monkeypatch.setattr(server, "WAIT_MAX_SECONDS", 1)
    monkeypatch.setattr(server, "WAIT_POLL_SECONDS", 0.05)
    _feed(monkeypatch, [_cmt("a", batch="b1", submitted_at="2026-12-01T00:00:00+00:00")])
    t0 = time.monotonic()
    out = asyncio.run(server.wait_for_document_review("d1", timeout_seconds=100_000))
    assert out["waiting"] is True and time.monotonic() - t0 < 5


def test_wait_for_document_review_after_batch_catches_one_submitted_between_calls(monkeypatch):
    # The agent applied b1, its wait timed out, and b2 was submitted before it called again:
    # passing after_batch_id=b1 returns b2 at once instead of waiting for a third review.
    b1 = _cmt("a", batch="b1", submitted_at="2026-12-01T00:00:00+00:00")
    b2 = _cmt("n", batch="b2", submitted_at="2026-12-02T00:00:00+00:00")
    calls = _feed(monkeypatch, [b1, b2])
    out = asyncio.run(server.wait_for_document_review("d1", after_batch_id="b1", workspace="acme"))
    assert out["batch_id"] == "b2" and calls == [("d1", "acme")]
    with pytest.raises(ValueError):
        asyncio.run(server.wait_for_document_review("d1", after_batch_id="nope"))


def test_wait_for_document_review_passes_api_errors_through(monkeypatch):
    _feed(monkeypatch, {"error": True, "status": 404, "detail": "Document not found"})
    out = asyncio.run(server.wait_for_document_review("d1"))
    assert out["status"] == 404


def test_wait_for_document_review_is_a_native_async_tool():
    import inspect
    assert inspect.iscoroutinefunction(server.wait_for_document_review)
