"""ros MCP tool ↔ API route map, for scoped-agent-key enforcement (increment 1).

See docs/agent-tool-enforcement-increment-1.md. Maps each API WRITE route to its ros tool name so a
bound agent's write can be checked against its effective allow-list (services/agent_authz). Keys are
NORMALIZED (path params → ``{}``) so the map is robust to route param-name differences between the
ros MCP's f-strings and the FastAPI route templates — only the path STRUCTURE matters.

Increment-1 scope: enforce WRITES (POST/PUT/PATCH/DELETE). Reads (GET) are not allow-list-checked
yet (tenant scope still applies) — they're a fast-follow; that also keeps multi-call tools working
(e.g. create_task's helper GETs for release/label/milestone resolution).
"""

import re

_PARAM = re.compile(r"\{[^}]+\}")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def normalize(path: str) -> str:
    """Collapse ``{param}`` segments to ``{}`` so param-name differences don't matter."""
    return _PARAM.sub("{}", path or "")


# (METHOD, route path incl. /api/v1 prefix) -> ros tool name. WRITES only. Paths mirror the
# `_request(...)` calls in apps/mcp/server.py; they are normalized at load time below.
_RAW: dict[tuple[str, str], str] = {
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
}

TOOL_ROUTES: dict[tuple[str, str], str] = {(m, normalize(p)): t for (m, p), t in _RAW.items()}

# Read capabilities (GET) — listed so a map-integrity test can cover EVERY BUILTIN_ROLES capability;
# reads are not allow-list-enforced in increment 1.
READ_TOOLS = frozenset({
    "get_document", "get_issue", "get_issue_context", "get_issue_links", "list_issues",
    "search_code", "find_similar_issues", "assemble_context", "get_prior_directions",
})

# Always allowed for a bound agent (the MCP's own resolution plumbing) so enforcement never breaks
# the transport itself. Add run-telemetry / lifecycle routes here as `warn` mode surfaces them.
_BASELINE_RAW = {
    ("GET", "/api/v1/repos/{owner}/{repo}"),   # _repo_id resolution
    ("GET", "/api/v1/auth/api-key"),           # key status / whoami
}
BASELINE = {(m, normalize(p)) for (m, p) in _BASELINE_RAW}


def resolve_tool(method: str, route_path: str) -> str | None:
    """The ros tool name for a WRITE route, or None if the write route is unmapped."""
    return TOOL_ROUTES.get(((method or "").upper(), normalize(route_path)))
