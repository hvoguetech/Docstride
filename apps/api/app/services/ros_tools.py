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
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/plan"):                                 "get_plan",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/feedback"):                             "get_feedback",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/feedback-items"):                       "get_feedback",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/questions"):                            "list_questions",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/files"):                                "list_issue_files",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/team"):                                 "get_issue_team",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/checks"):                               "list_checks",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/builds"):                               "list_artifacts",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/builds/{artifact_id}"):                 "read_artifact",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/builds/{artifact_id}/file"):            "read_artifact",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/next"):                                 "get_issue_next",
    ("GET",    "/api/v1/repos/{owner}/{repo}/issues/{n}/files/{f}/read"):                       "read_issue_file",
    ("GET",    "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/revisions"):                   "list_document_revisions",
    ("GET",    "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/revisions/diff"):              "diff_document_revisions",
    ("GET",    "/api/v1/repos/{owner}/{repo}/agent/claims"):                                   "list_my_claims",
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
    ("POST", "/api/v1/repos/{owner}/{repo}/graph/ask"):                "graph_ask",
    ("POST", "/api/v1/repos/{owner}/{repo}/issues/{n}/check-transition"): "check_issue_transition",  # POST read
    # ── writes ────────────────────────────────────────────────────────────────
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/claim-issue"):                              "claim_issue",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/release"):                                  "release_claim",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/carryover"):                           "save_carryover",
    ("POST",   "/api/v1/repos/{owner}/{repo}/tasks/create"):                                   "create_task",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues"):                                          "create_task",
    ("POST",   "/api/v1/repos/{owner}/{repo}/tasks/{id}/dependency"):                           "add_dependency",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/parent"):                               "set_parent",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/links"):                                "link_issues",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/comments"):                             "add_comment",
    # agent work journal
    ("PUT",    "/api/v1/repos/{owner}/{repo}/issues/{n}/plan"):                                 "set_plan",
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/issues/{n}/plan/steps/{step}"):                    "update_plan_step",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/progress"):                             "post_progress",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/feedback/{c}/addressed"):               "mark_feedback_addressed",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/feedback-items"):                       "add_feedback",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/feedback-items/{item_id}/address"):     "address_feedback",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/questions"):                            "ask_question",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/questions/{q}/answer"):                 "answer_question",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/subtasks"):                             "create_subtasks",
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
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/hand-off"):                                  "hand_off",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/claim-handoff"):                             "claim_handoff",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/checks"):                               "record_check",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/builds"):                               "record_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/report-blocker"):                            "report_blocker",
    ("POST",   "/api/v1/repos/{owner}/{repo}/context/directions/promote"):                      "promote_direction",
    ("POST",   "/api/v1/proposals"):                                                            "create_proposal",
    # ── agent-first P0.1: every write the MCP server calls is mapped (guarded by
    #    tests/test_ros_tools_coverage.py, which fails on any unmapped MCP write) ─────────────────
    ("POST",   "/api/v1/repos/{owner}/{repo}/tasks/{id}/close"):                                "close_work",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/revision"):               "update_document",
    ("POST",   "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/folder"):                 "move_document",
    ("POST",   "/api/v1/repos/{owner}/{repo}/folders"):                                         "create_folder",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/references/{ref}"):             "remove_document_reference",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/documents/{doc_id}"):                   "link_document_to_issue",
    ("PUT",    "/api/v1/repos/{owner}/{repo}/issues/{n}/documents/{doc_id}/primary"):           "set_primary_spec",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/issues/{n}/documents/{doc_id}"):                   "unlink_document_from_issue",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/request-review"):               "request_document_review",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/reviews"):                      "submit_document_review",
    # document comment threads — open threads block approval, so the doc's author agent must see,
    # answer and resolve them (repo + workspace documents)
    ("GET",    "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/comments"):                     "list_document_comments",
    ("GET",    "/api/v1/workspaces/{slug}/documents/{doc_id}/comments"):                        "list_document_comments",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/comments"):                     "add_document_comment",
    ("POST",   "/api/v1/workspaces/{slug}/documents/{doc_id}/comments"):                        "add_document_comment",
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/comments/{comment_id}/resolve"): "resolve_document_comment",
    ("PATCH",  "/api/v1/workspaces/{slug}/documents/{doc_id}/comments/{comment_id}/resolve"):    "resolve_document_comment",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/milestones"):                               "create_milestone",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/{n}/assets"):                               "attach_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/issues/milestones/{milestone_id}/assets"):         "attach_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/releases/{release_id}/assets"):                    "attach_artifact",
    # The local-store upload fallback (dev, no S3 presign) — the byte upload between init and complete.
    ("PUT",    "/api/v1/repos/{owner}/{repo}/assets/{asset_id}/upload-local"):                  "attach_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/assets/{asset_id}/complete"):                      "attach_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/assets/{asset_id}/share"):                         "attach_artifact",
    ("POST",   "/api/v1/repos/{owner}/{repo}/notes"):                                           "create_note",
    ("POST",   "/api/v1/repos/{owner}/{repo}/notes/{note_id}/promote"):                         "promote_note",
    ("POST",   "/api/v1/proposals/{proposal_id}/decide"):                                       "decide_proposal",
    ("POST",   "/api/v1/repos/{owner}/{repo}/code-index/reindex"):                              "reindex_code",
    ("POST",   "/api/v1/repos/{owner}/{repo}/graph/dedup/merge"):                               "graph_dedup_merge",
    ("POST",   "/api/v1/repos/{owner}/{repo}/graph/conflicts/resolve"):                         "graph_conflict_resolve",
    # ── agent-first P0.2: drafts + spec stages (approve / request-changes stay human-only) ─────────
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/publish"):                      "publish_document_draft",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/draft"):                        "discard_document_draft",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/submit-for-review"):            "submit_spec_for_review",
    ("POST",   "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/resume-editing"):               "resume_spec_editing",
    # ── agent-first P0.3: structure edits (agent-gated to unapproved, unlocked specs) ───────────────
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/sections/{section_id}"):        "update_spec_section",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/sections/{section_id}"):        "delete_spec_section",
    ("PATCH",  "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}"): "update_acceptance_criterion_text",
    # ── version labels + stages (protected labels stay human-only in the service) ──────────────────
    ("PUT",    "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/labels/{key}"):                 "set_version_label",
    ("DELETE", "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/labels/{key}"):                 "set_version_label",
    ("PUT",    "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/stage"):                        "set_document_stage",
    ("PUT",    "/api/v1/workspaces/{slug}/documents/{doc_id}/labels/{key}"):                    "set_version_label",
    ("DELETE", "/api/v1/workspaces/{slug}/documents/{doc_id}/labels/{key}"):                    "set_version_label",
    ("PUT",    "/api/v1/workspaces/{slug}/documents/{doc_id}/stage"):                           "set_document_stage",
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
    # Run telemetry — every agent opens / heartbeats / closes its run (agent-first P0.1).
    ("POST", "/api/v1/runs/open"),
    ("POST", "/api/v1/runs/{run_id}/heartbeat"),
    ("POST", "/api/v1/runs/{run_id}/close"),
}
BASELINE = {(m, normalize(p)) for (m, p) in _BASELINE_RAW}


def resolve_tool(method: str, route_path: str) -> str | None:
    """The ros tool name for a route (read or write), or None if the route is not a governed tool."""
    return TOOL_ROUTES.get(((method or "").upper(), normalize(route_path)))
