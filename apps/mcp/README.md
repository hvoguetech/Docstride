# GPM MCP Server

An [MCP](https://modelcontextprotocol.io) server that exposes the **agent development
loop** of AI-Enabled Git Project Management as typed tools. Any MCP-capable agent
(Claude Code, Claude Desktop, custom Agent-SDK agents) can drive spec work through it
without hand-rolling HTTP — auth, gates, and enforcement all stay server-side.

It is a thin wrapper: each tool calls an existing FastAPI endpoint over `httpx`.

## Tools

| Tool | Wraps | Purpose |
|---|---|---|
| `list_ready_work` | `GET /tasks/queue` | work items ready to claim |
| `create_task` | `POST /tasks/create` | file a new task / bug / sub-task (discovered work) |
| `get_issue_context` | `GET /agent/context` | spec sections + ACs + ranked context window + instructions |
| `assemble_context` | `POST /context/assemble` | budgeted, trust-ranked retrieval for a free-text query |
| `claim_issue` | `POST /agent/claim-issue` | claim work (claim gate + spec lock) |
| `update_acceptance_criterion` | `POST /agent/update-ac-status` | mark an AC met/waived with evidence |
| `pre_close_check` | `GET /agent/pre-close-check` | staleness / lock / AC check before closing |
| `close_work` | `POST /tasks/{id}/close` | close (AC close gate; advances readiness to done) |
| `report_blocker` | `POST /agent/report-blocker` | bounce an inadequate spec to needs_rework |
| `update_section_status` | `PATCH /agent/sections/{id}/status` | set a section's implementation status |
| `get_section_locks` | `GET /agent/section-locks` | who holds which section lock |
| `attach_artifact` | `POST .../{issues\|releases}/.../assets` → PUT → `/complete` | upload a file artifact (build/log/binary/archive) to an issue or release; optional public link |
| `create_document` | `POST /documents` | create/upload a knowledge or spec document (text/markdown) |
| `request_document_review` | `POST /documents/{id}/request-review` | route a doc into specific people's review queues (the handoff step) |
| `list_review_queue` | `GET /reviews` | the calling identity's review queue — docs routed to them, across repos |
| `list_document_reviewers` | `GET /documents/{id}/reviews` | who a doc is routed to + each reviewer's decision + rollup status |
| `submit_document_review` | `POST /documents/{id}/reviews` | the calling reviewer records approved / changes_requested |

> Note: this table lists the headline tools; the server currently defines ~78 tools in total
> (work loop, context, graph substrate, specs/docs, governance, releases, runs). See `server.py`.

## Setup

```bash
pip install -r apps/mcp/requirements.txt
```

Generate an agent API key (one-time): `POST /api/v1/repos/{owner}/{repo}/tasks/api-key`
→ a `gpc_...` token.

## Configuration (env)

| Var | Default | Notes |
|---|---|---|
| `GPM_API_URL` | `http://localhost:4000` | base API URL |
| `GPM_API_KEY` | — | agent API key (`gpc_...`) |
| `GPM_OWNER` | — | default repo owner (tools also accept `owner`) |
| `GPM_REPO` | — | default repo name (tools also accept `repo`) |
| `MCP_TRANSPORT` | `stdio` | `stdio` \| `streamable-http` \| `sse` |

## Run

```bash
# Local agents (Claude Code / Desktop) — stdio
python apps/mcp/server.py

# Hosted / remote agents — streamable HTTP
MCP_TRANSPORT=streamable-http python apps/mcp/server.py
```

## Claude Code / Desktop registration (`.mcp.json`)

```json
{
  "mcpServers": {
    "gpm": {
      "command": "python",
      "args": ["apps/mcp/server.py"],
      "env": {
        "GPM_API_URL": "http://localhost:4000",
        "GPM_API_KEY": "gpc_your_key_here",
        "GPM_OWNER": "alice",
        "GPM_REPO": "my-repo"
      }
    }
  }
}
```

## Tests

```bash
pip install -r apps/mcp/requirements-dev.txt
cd apps/mcp && python -m pytest
```

The suite (`test_server.py`) is hermetic: it mocks httpx at the transport layer and
stubs the `mcp` package (`conftest.py`), so it needs no running backend, no network,
and no `mcp` install. It covers auth-header selection (`gpc_` keys go to `X-API-Key`,
JWTs to `Authorization: Bearer`), path/method/query construction, body serialization,
and response/error handling.

## Typical loop

`list_ready_work` → `get_issue_context(n)` → `claim_issue(n)` → implement →
`update_acceptance_criterion(...)` per AC (with evidence) → `pre_close_check` →
`close_work`. If the spec is wrong: `report_blocker(n, reason)`.
