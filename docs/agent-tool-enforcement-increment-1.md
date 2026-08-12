# Enforcement increment 1 — scoped agent keys + ros-tool allow-list (implementation spec)

> The gating prerequisite for `external-pipelines-plan.md`. Today a `gpc_` API key authenticates as a
> **full-access `User`** with no binding to any `AgentDefinition`/`AgentRole`, and **no endpoint checks
> the allow-list** (`middleware/auth.py:57-64`). This increment makes an agent key **scoped**: bound
> to a definition, confined to that definition's ros-tool allow-list and its workspace. Until this
> ships, no customer-hosted crew can be let in — its key would be a full-access backdoor.

## Goal & the boundary

For a **bound (enforced) agent key**: every request must resolve to a ros tool in its `allowed_tools`
and target its own workspace, else **403**. **Non-agent** users and **legacy unbound** agent keys are
unaffected (grandfathered) so nothing in production breaks on day one. The API is the boundary — the
ros MCP is a thin proxy (`apps/mcp/server.py`), so a key can hit the API directly; enforcement must
live server-side, not in the MCP.

## What exists (grounding)

- **Auth:** `get_current_user_or_api_key` → `User` by `User.api_key == gpc_…` (`middleware/auth.py:46-73`).
  Returns a full-access user; agent-users get the structural `agent` workspace role (`members.py`).
- **Allow-list source:** `agent_registry.get_effective_config(db, workspace, repository, key)` →
  `EffectiveConfig.tool_policy` — the role-inherited ros-tool allow-list (`agent_registry.py:133-164`);
  role capabilities via `agent_role_registry.capabilities_for` (`:82`).
- **Tool names** are the canonical strings in `BUILTIN_ROLES[*].capabilities` / the frontend
  `CAPABILITY_CATALOG` (e.g. `get_document`, `create_task`, `create_proposal`, `add_comment`).
- **Release actions are already human-gated** (`_require_human` on `POST /proposals/{id}/decide`, etc.)
  and are **not** ros tools — so "proposals-only / no human-only actions" is already partly true; this
  increment adds the *positive* allow-list on top.

## Design

**Bound agent** = an agent-`User` linked to a workspace + `AgentDefinition.key`. Its `gpc_` key then
carries a resolved `allowed_tools` set. **Enforcement** = for such a caller, map the request → a tool
name and require membership; confine to the bound workspace.

### 1. Binding (migration)
Add to `users` (nullable → legacy rows stay unbound/grandfathered):
- `agent_definition_key` `String(80)` — the bound `AgentDefinition.key`.
- `agent_workspace_id` `UUID FK workspaces(id) ON DELETE CASCADE` — the tenant the key acts in.

A key is **enforced** iff `user_type='agent' AND agent_definition_key IS NOT NULL`.
(The external-pipelines build later moves this binding onto `external_agents`; the resolver below is
the single place that would change.)

### 2. Request → tool map (central, one file)
`app/security/ros_tools.py` — the authoritative `(method, route_path) → tool_name` map for every
ros-exposed endpoint, keyed by the FastAPI **route path template** (stable, unlike the concrete URL):

```python
TOOL_ROUTES: dict[tuple[str, str], str] = {
    ("POST",  "/api/v1/repos/{owner}/{repo}/tasks"):                      "create_task",
    ("POST",  "/api/v1/repos/{owner}/{repo}/tasks/{n}/dependencies"):     "add_dependency",
    ("POST",  "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/sections"):"create_spec_section",
    ("POST",  "/api/v1/proposals"):                                       "create_proposal",
    ("POST",  "/api/v1/repos/{owner}/{repo}/agent/report-blocker"):       "report_blocker",
    # … full set below …
}
# Baseline endpoints every enforced agent may always call (the MCP's own plumbing):
BASELINE = {"GET /api/v1/repos/{owner}/{repo}", "GET /api/v1/auth/api-key", "GET /api/v1/me/agent-policy"}
```

Source of truth for the tool names: `BUILTIN_ROLES` capabilities. A CI test asserts every capability
string appears as a value in `TOOL_ROUTES` (or is explicitly listed read-only), so the map can't drift.

### 3. Resolver + enforcement (`app/services/agent_authz.py`)
```python
@dataclass
class AgentPolicy:
    workspace_id: uuid.UUID
    allowed_tools: frozenset[str]

def policy_for(db, user) -> AgentPolicy | None:
    """None → not an enforced agent (human, or legacy unbound agent). Else the resolved allow-list."""
    if user.user_type != "agent" or not user.agent_definition_key or not user.agent_workspace_id:
        return None
    ws = db.get(Workspace, user.agent_workspace_id)
    cfg = agent_registry.get_effective_config(db, ws, None, user.agent_definition_key)
    return AgentPolicy(ws.id, frozenset(cfg.tool_policy)) if cfg else AgentPolicy(user.agent_workspace_id, frozenset())

def enforce(db, user, method, route_path, *, target_workspace_id=None) -> None:
    pol = policy_for(db, user)
    if pol is None:
        return  # grandfathered / human
    if f"{method} {route_path}" in BASELINE:
        return
    tool = TOOL_ROUTES.get((method, route_path))
    if tool is None or tool not in pol.allowed_tools:
        _deny_or_warn(user, tool, route_path)          # 403 (or warn — see rollout)
    if target_workspace_id and target_workspace_id != pol.workspace_id:
        _deny_or_warn(user, "cross-tenant", route_path) # 403
```

### 4. Wiring — one global dependency, not 25 decorators
Add a single app-level dependency (or middleware) that runs after auth on the ros-exposed routers:
resolve `request.scope["route"].path` + method, resolve the target workspace from path params
(`{owner}/{repo}` → repo → `workspace_id`, or `{slug}` → workspace), and call `enforce(...)`.
Because it keys on the **route template**, it needs no per-endpoint edits. Endpoints keep
`Depends(get_current_user_or_api_key)` unchanged.

> Confinement rule: for an enforced agent, a request that maps to **no** tool (unmapped route) is
> **denied** — bound agents may reach only their allow-listed ros tools + `BASELINE`. This is what
> makes it a real boundary rather than a filter on known-write routes.

### 5. Minting a scoped key
Owner-only: `POST /workspaces/{slug}/agents/{key}/mint-key` → creates/binds an agent-`User`
(`user_type='agent'`, `agent_definition_key=key`, `agent_workspace_id=ws.id`), sets a fresh `gpc_`
key, returns it once. This is the first issuer of **scoped** keys (vs. today's full-access
`/tasks/api-key`). Rotating re-mints; revoke clears `api_key`.

### 6. Rollout safety
`AGENT_TOOL_ENFORCEMENT` setting: `enforce` (403) | `warn` (allow + log+metric) | `off`. Ship in
**`warn`** first — every bound-agent tool call logs `{agent, tool, route, would_block}` so we see the
real tool surface before flipping to `enforce`. Unbound legacy keys are never affected in any mode.

## Full `TOOL_ROUTES` write set (increment 1 scope)
Enforce **writes** now (reads are already repo-access-scoped and lower-risk; add them in the
fast-follow). From `BUILTIN_ROLES`: `create_task, add_dependency, set_parent, link_issues,
create_spec_section, update_section_status, create_acceptance_criterion, update_acceptance_criterion,
extract_spec_sections_from_body, add_document_reference, create_proposal, add_comment, mark_dev_done,
report_blocker, link_commit, link_pull_request, create_release, attach_issue_to_release, update_issue,
promote_direction`. Each gets a `(method, route_path) → name` row (map its ros tool in
`apps/mcp/server.py` to the `_request(...)` path it calls). Reads (`get_document, get_issue,
get_issue_context, list_issues, search_code, find_similar_issues, assemble_context,
get_prior_directions`) → listed read-only, enforced in the fast-follow.

## Tests (`tests/test_agent_tool_enforcement.py`)
1. **Allowed** — a bound agent (role = `developer`) calling `mark_dev_done` → 200.
2. **Denied tool** — same agent calling `create_release` (not in `developer`) → 403 in `enforce` mode.
3. **Confinement** — bound agent hitting an unmapped route → 403.
4. **Cross-tenant** — bound agent targeting another workspace's repo → 403.
5. **Baseline** — bound agent `GET /repos/{o}/{r}` (repo resolve) → 200 even if not in allow-list.
6. **Grandfathered** — legacy agent (no `agent_definition_key`) → unaffected (200), warn logged.
7. **Human** — a human user → unaffected.
8. **warn mode** — denied tool → 200 + a `would_block` log/metric, no 403.
9. **Map integrity** — every `BUILTIN_ROLES` capability is in `TOOL_ROUTES` or the read-only list.

## Out of scope (later)
- Read-tool enforcement (fast-follow).
- Moving the binding onto `external_agents` + the full command/trigger registry (external-pipelines).
- Per-(agent, command) keys, rotation UX, HMAC push signing (external-pipelines transport).

## Open questions
- **Target-workspace resolution cost** — resolving `{owner}/{repo}` → `workspace_id` per request adds a
  lookup; cache by repo, or thread the already-resolved repo from the endpoint? (Lean: small cached
  resolver in the dependency.)
- **Legacy agent-member keys** — do we migrate existing full-access agent members to bound keys, or
  leave them grandfathered and only scope *new* external-agent keys? (Lean: grandfather; scope new.)
- **Deny response shape** — 403 with `{error, tool, allowed:false}` so a crew/MCP surfaces the reason
  (mirrors the ros `_request` error passthrough).
