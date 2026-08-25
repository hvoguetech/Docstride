"""ros MCP tool ↔ API route map, for scoped-agent-key enforcement.

See docs/agent-tool-enforcement-increment-1.md. Maps each governed ros-tool API route (READ and
WRITE) to its tool name so a bound agent's call can be checked against its effective allow-list
(services/agent_authz). Keys are NORMALIZED (path params → ``{}``) so the map is robust to route
param-name differences between the ros MCP's f-strings and the FastAPI route templates — only the
path STRUCTURE matters.

Enforcement classifies by TOOL, not HTTP method: several "read" tools are POST (assemble_context,
query_project_data, the find_similar_issues draft path), so they MUST be mapped here or they'd be
mistaken for disallowed writes. A request that maps to no governed tool is: allowed if it's a GET
(unmapped reads — e.g. a tool's internal resolution GETs — pass, tenant-scoped), denied if it's a
write (bound agents are confined to their allow-listed write tools + BASELINE).
"""

import re

_PARAM = re.compile(r"\{[^}]+\}")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def normalize(path: str) -> str:
    """Collapse ``{param}`` segments to ``{}`` so param-name differences don't matter."""
    return _PARAM.sub("{}", path or "")


# (METHOD, route path incl. /api/v1 prefix) -> ros tool name. Mirrors the `_request(...)` calls in
# apps/mcp/server.py; normalized at load time below. Covers READS + WRITES.
_RAW: dict[tuple[str, str], str] = {
    # ── reads (incl. POST-reads) ──────────────────────────────────────────────
    ("GET",  "/api/v1/repos/{owner}/{repo}/documents/{doc_id}"):        "get_document",
    ("GET",  "/api/v1/repos/{owner}/{repo}/issues/{n}"):               "get_issue",
    ("GET",  "/api/v1/repos/{owner}/{repo}/agent/context"):            "get_issue_context",
    ("GET",  "/api/v1/repos/{owner}/{repo}/issues/{n}/links"):         "get_issue_links",
    ("GET",  "/api/v1/repos/{owner}/{repo}/issues"):                   "list_issues",
    ("GET",  "/api/v1/repos/{owner}/{repo}/code-index/search"):        "search_code",
    ("GET",  "/api/v1/repos/{owner}/{repo}/issues/{n}/similar"):       "find_similar_issues",
    ("POST", "/api/v1/repos/{owner}/{repo}/issues/similar"):           "find_similar_issues",
    ("POST", "/api/v1/repos/{owner}/{repo}/context/assemble"):         "assemble_context",
    ("POST", "/api/v1/repos/{owner}/{repo}/kb/ask"):                   "query_project_data",
    ("GET",  "/api/v1/repos/{owner}/{repo}/context/directions"):       "get_prior_directions",
    ("GET",  "/api/v1/repos/{owner}/{repo}/tasks/queue"):              "list_ready_work",
    # ── writes ────────────────────────────────────────────────────────────────
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/claim-issue"):                              "claim_issue",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/carryover"):                           "save_carryover",
    ("POST",   "/api/v1/repos/{owner}/{repo}/tasks/create"):                                   "create_task",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues"):                                          "create_task",
    ("POST",   "/api/v1/repos/{owner}/{repo}/tasks/{id}/dependency"):                           "add_dependency",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/parent"):                               "set_parent",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/links"):                                "link_issues",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/comments"):                             "add_comment",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/prs"):                                  "link_pull_request",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/commits"):                              "link_commit",
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/issues/{n}"):                                      "update_issue",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/sections"):               "create_spec_section",
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/agent/sections/{section_id}/status"):              "update_section_status",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/sections/{section_id}/acceptance-criteria"): "create_acceptance_criterion",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/agent/sections/{section_id}/acceptance-criteria/{ac_id}"): "delete_acceptance_criterion",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/update-ac-status"):                          "update_acceptance_criterion",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/extract-from-body"):            "extract_spec_sections_from_body",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/references/{ref}"):             "add_document_reference",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents"):                                       "create_document",
    ("POST",   "/api/v1/repos/{owner}/{repo}/releases"):                                        "create_release",
    ("POST",   "/api/v1/repos/{owner}/{repo}/releases/{release_id}/issues"):                    "attach_issue_to_release",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/mark-dev-done"):                             "mark_dev_done",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/report-blocker"):                            "report_blocker",
    ("POST",   "/api/v1/repos/{owner}/{repo}/context/directions/promote"):                      "promote_direction",
    ("POST",   "/api/v1/proposals"):                                                            "create_proposal",
    # ── agent-driven approval workflows (atlas #680) — the approvals agent's surface ───────────
    ("GET",  "/api/v1/workspaces/{slug}/approvals/runs"):                    "list_approval_runs",
    ("GET",  "/api/v1/workspaces/{slug}/approvals/runs/{run_id}"):          "get_approval_run",
    ("POST", "/api/v1/workspaces/{slug}/approvals/runs/{run_id}/advance"):  "advance_approval_run",
    ("POST", "/api/v1/workspaces/{slug}/approvals/runs/{run_id}/ask"):      "ask_approval_question",
    ("POST", "/api/v1/workspaces/{slug}/approvals/runs/{run_id}/answer"):   "answer_approval_question",
    ("POST", "/api/v1/workspaces/{slug}/approvals/runs/{run_id}/reject"):   "reject_approval_run",
}

TOOL_ROUTES: dict[tuple[str, str], str] = {(m, normalize(p)): t for (m, p), t in _RAW.items()}

# Always allowed for a bound agent (the MCP's own resolution plumbing) so enforcement never breaks
# the transport itself. Add run-telemetry / lifecycle routes here as `warn` mode surfaces them.
_BASELINE_RAW = {
    ("GET", "/api/v1/repos/{owner}/{repo}"),   # _repo_id resolution
    ("GET", "/api/v1/auth/api-key"),           # key status / whoami
    # External-pipeline crew transport — a bound agent must reach its own pull/outcome loop.
    ("GET", "/api/v1/agent/work"),
    ("POST", "/api/v1/agent/work/{invocation_id}/claim"),
    ("POST", "/api/v1/agent/outcomes"),
}
BASELINE = {(m, normalize(p)) for (m, p) in _BASELINE_RAW}


def resolve_tool(method: str, route_path: str) -> str | None:
    """The ros tool name for a route (read or write), or None if the route is not a governed tool."""
    return TOOL_ROUTES.get(((method or "").upper(), normalize(route_path)))
