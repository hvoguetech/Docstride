"""The Docstride MCP server (the `ros` server agents connect to).

Exposes the agent development loop as typed MCP tools so any MCP-capable agent can
drive spec work without hand-rolling HTTP. Each tool is a thin, typed wrapper over an
existing FastAPI endpoint (auth + gates + enforcement all stay server-side).

Served by the API itself at ``/mcp`` (streamable HTTP; see ``mount_on`` and app/main.py), so a
running API is all an agent needs: ``http://localhost:4000/mcp`` locally.

It can still run on its own, e.g. as stdio for a local agent, from apps/api:
    python -m app.mcp_server
or as a separate streamable-HTTP server:
    MCP_TRANSPORT=streamable-http python -m app.mcp_server

Config (env):
    GPM_API_URL   base API URL                      (default: this API, http://127.0.0.1:$PORT)
    GPM_API_KEY   agent API key (gpc_...)            fallback credential (stdio/local)
    GPM_OWNER     default repository owner           (optional; tools/headers override)
    GPM_REPO      default repository name            (optional; tools/headers override)
    MCP_TRANSPORT stdio | streamable-http | sse      (default stdio)

Auth + scope (per-client when hosted over HTTP):
    Each connecting agent sends its OWN credential as the `X-API-Key: gpc_...` header
    (generate one in the web app under Settings → Agent Access); the server forwards it to
    the backend so every agent acts as ITSELF. If no per-request header is present, it falls
    back to GPM_API_KEY (stdio / local runs).

    Target repository is resolved per call as: explicit tool args → `X-GPM-Owner` /
    `X-GPM-Repo` headers → GPM_OWNER / GPM_REPO env. The headers let ONE hosted MCP serve
    many projects, each scoping itself via its own local .mcp.json — so owner/repo is a
    per-project client concern, NOT a server-wide default. Do not bake a real owner/repo
    into a shared hosted server's env.
"""

from __future__ import annotations

import base64
import functools
import inspect
import json
import os
import time
from typing import Any, Optional

import anyio
import anyio.to_thread
import httpx
from mcp.server.fastmcp import FastMCP

# Served from inside the API, the tools call that same API over loopback (on its own port), so each
# call goes through the normal auth, gates and enforcement with the caller's own key.
API_URL = (os.environ.get("GPM_API_URL") or f"http://127.0.0.1:{os.environ.get('PORT', '4000')}").rstrip("/")
API_KEY = os.environ.get("GPM_API_KEY", "")
DEFAULT_OWNER = os.environ.get("GPM_OWNER", "")
DEFAULT_REPO = os.environ.get("GPM_REPO", "")

# DNS-rebinding protection is decided inside FastMCP.__init__ from the host arg, so the
# hosted-transport config (bind host/port + disabling the localhost-only Host check) MUST
# be passed to the CONSTRUCTOR — mutating mcp.settings.* afterwards is too late and the
# public Host header gets rejected with HTTP 421.
_TRANSPORT = os.environ.get("MCP_TRANSPORT", "stdio")
_fastmcp_kwargs: dict = {}
if _TRANSPORT in ("streamable-http", "sse"):
    _fastmcp_kwargs["host"] = "0.0.0.0"
    _fastmcp_kwargs["port"] = int(os.environ.get("PORT", "8000"))
    # Stateless HTTP: each request is independent, so a tool reliably sees the CURRENT
    # request's headers — avoids the documented stale-session-context bug where tools
    # keep seeing the first request's headers, which would break per-client auth.
    _fastmcp_kwargs["stateless_http"] = True
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        # Hosted behind Railway's edge and guarded by the API-key layer, so the
        # localhost DNS-rebinding check (which 421s the public Host header) is disabled.
        _fastmcp_kwargs["transport_security"] = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
    except Exception:
        pass  # a non-localhost host alone already makes the SDK skip the check

mcp = FastMCP("ros-agent", **_fastmcp_kwargs)


# Tools run on worker threads. The SDK calls a plain (sync) tool directly on its one event loop, and
# every tool here makes a blocking httpx call (up to 30s; 120s for uploads) — so when hosted, one
# agent's slow call stalled every other agent's. Each sync tool is registered as an async wrapper that
# runs it via anyio.to_thread, which carries the request's context into the thread, so
# _incoming_headers() still sees THIS caller's key. The module-level name stays the plain function
# (tests and internal callers use it directly). anyio's default limiter caps it at 40 calls at once.
_register_tool = mcp.tool


def _tool(*dargs, **dkwargs):
    def decorate(fn):
        if inspect.iscoroutinefunction(fn):
            _register_tool(*dargs, **dkwargs)(fn)
            return fn

        @functools.wraps(fn)
        async def run_in_thread(*args, **kwargs):
            return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs))

        _register_tool(*dargs, **dkwargs)(run_in_thread)
        return fn

    return decorate


mcp.tool = _tool


# ── transport helpers ─────────────────────────────────────────────────────────


def _repo(owner: str, repo: str) -> tuple[str, str]:
    """Resolve the target repository, in priority order:
      1. explicit tool args (``owner``/``repo``),
      2. per-request ``X-GPM-Owner`` / ``X-GPM-Repo`` headers — set per project in the
         client's .mcp.json, so one hosted MCP can serve many projects, each scoped by
         its own local config,
      3. the ``GPM_OWNER`` / ``GPM_REPO`` env defaults (stdio / single-project use).
    """
    h = _incoming_headers()
    o = owner or h.get("x-gpm-owner") or DEFAULT_OWNER
    r = repo or h.get("x-gpm-repo") or DEFAULT_REPO
    if not o or not r:
        raise ValueError(
            "owner and repo are required — pass them as tool args, send X-GPM-Owner/"
            "X-GPM-Repo headers (per-project .mcp.json), or set GPM_OWNER/GPM_REPO"
        )
    return o, r


def _incoming_headers() -> dict:
    """Lower-cased headers of the HTTP request currently being handled (hosted transports).

    Returns {} for stdio or when no HTTP request is active. Tries the official mcp SDK's
    request context first, then header-accessor helpers, so per-client auth keeps working
    across SDK versions.
    """
    # 1) Official mcp SDK: the active request context carries the Starlette Request.
    try:
        req = mcp.get_context().request_context.request  # type: ignore[union-attr]
        hdrs = getattr(req, "headers", None)
        if hdrs is not None:
            return {k.lower(): v for k, v in hdrs.items()}
    except Exception:
        pass
    # 2) Header-accessor helper (official mcp SDK or the standalone fastmcp package).
    for _modpath in ("mcp.server.fastmcp.server", "fastmcp.server.dependencies"):
        try:
            _mod = __import__(_modpath, fromlist=["get_http_headers"])
            _fn = getattr(_mod, "get_http_headers", None)
            if _fn is None:
                continue
            try:
                hdrs = _fn(include_all=True)
            except TypeError:
                hdrs = _fn()
            if hdrs:
                return {str(k).lower(): v for k, v in dict(hdrs).items()}
        except Exception:
            pass
    return {}


def _auth_header() -> dict:
    """The credential to forward to the backend for THIS call.

    Per-client when hosted over HTTP: forward the caller's own X-API-Key / Authorization so
    each agent authenticates as itself. Falls back to the configured GPM_API_KEY for stdio /
    local use (or a single-tenant hosted setup). The backend recognizes gpc_ agent keys only
    via X-API-Key; a real JWT goes via Authorization.
    """
    h = _incoming_headers()
    xkey = h.get("x-api-key")
    if xkey:
        return {"X-API-Key": xkey}
    authz = h.get("authorization")
    if authz:
        return {"Authorization": authz}
    if API_KEY:
        return {"X-API-Key": API_KEY} if API_KEY.startswith("gpc_") else {"Authorization": f"Bearer {API_KEY}"}
    return {}


def _error_message(detail: Any) -> str:
    """One readable line from an API error detail: pydantic 422 lists become "field: problem; …",
    gate/enforcement dicts use their message/reason, anything else is stringified."""
    if isinstance(detail, list):
        parts = []
        for e in detail:
            if isinstance(e, dict):
                loc = ".".join(str(x) for x in (e.get("loc") or []) if x not in ("body", "query", "path"))
                parts.append(f"{loc}: {e.get('msg', '')}" if loc else str(e.get("msg", e)))
            else:
                parts.append(str(e))
        return "; ".join(parts)
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("reason") or detail.get("detail") or detail)
    return str(detail)


def _request(method: str, path: str, *, params: Optional[dict] = None, json: Optional[dict] = None) -> Any:
    """Call the FastAPI backend. Returns parsed JSON on success, or a structured
    {error, status, detail} dict on a 4xx/5xx so the agent gets the gate's reason
    (e.g. unmet acceptance criteria) rather than an opaque failure."""
    headers = {"Content-Type": "application/json", **_auth_header()}
    # Drop None values from bodies so optional fields use server defaults. Note: an
    # explicit empty dict ({}) is still sent as a body — endpoints that require a body
    # of all-optional fields (e.g. asset /complete) need {} present, not omitted.
    body = {k: v for k, v in json.items() if v is not None} if json is not None else None
    try:
        with httpx.Client(base_url=f"{API_URL}/api/v1", headers=headers, timeout=30.0) as client:
            resp = client.request(method, path, params=params, json=body)
    except httpx.HTTPError as e:
        return {"error": True, "status": None, "detail": f"Could not reach API at {API_URL}: {e}"}
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail")
        except Exception:
            detail = resp.text
        return {"error": True, "status": resp.status_code, "detail": detail, "message": _error_message(detail)}
    if resp.status_code == 204 or not resp.content:
        return {"ok": True}
    return resp.json()


def _repo_id(owner: str, repo: str) -> Any:
    """Resolve owner/repo → the repository's UUID. Proposals are keyed by ``repository_id`` (the
    /proposals API is top-level, not repo-scoped), so the proposal tools resolve the id here.
    Returns the id string on success, or the ``_request`` error dict on failure."""
    res = _request("GET", f"/repos/{owner}/{repo}")
    if isinstance(res, dict) and res.get("error"):
        return res
    return res.get("id") if isinstance(res, dict) else None


# ── tools: the agent development loop ──────────────────────────────────────────


@mcp.tool()
def list_ready_work(owner: str = "", repo: str = "", release: str = "",
                    priority: str = "", type: str = "",
                    include_claimed: bool = False, include_unready: bool = False) -> Any:
    """List work you can claim now — no unmet blockers, priority-ordered.

    By default it leaves out issues someone else has claimed and issues whose linked spec isn't
    approved + locked (claim_issue would refuse them). Your own claims are listed with
    claimed_by_you=true.

    Optional filters so an orchestrator targets the right slice:
      release  — scope to a release by NAME (drains that release, the planning unit)
      priority — critical | high | normal | low
      type     — task | bug | feature | epic | chore
      include_claimed — also list issues claimed by others (orchestrators)
      include_unready — also list issues whose spec isn't approved yet (planners)
    """
    o, r = _repo(owner, repo)
    params = {k: v for k, v in
              {"release": release, "priority": priority, "type": type}.items() if v}
    if include_claimed:
        params["include_claimed"] = "true"
    if include_unready:
        params["include_unready"] = "true"
    return _request("GET", f"/repos/{o}/{r}/tasks/queue", params=params or None)


@mcp.tool()
def release_claim(issue_number: int, reason: str = "", owner: str = "", repo: str = "") -> Any:
    """Give up your claim on an issue so another agent can take it (e.g. you're stopping, or it's
    not something you can do). Frees the lock and puts in-progress work back to open. Say why in
    `reason` — it's logged on the issue."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/release",
                    json={"issue_number": issue_number, "reason": reason or None})


@mcp.tool()
def list_my_claims(owner: str = "", repo: str = "") -> Any:
    """Issues you currently have claimed in this repo, with how long you've held each and the
    state of your run on it — use it to resume your work or release what you won't finish."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/agent/claims")


@mcp.tool()
def get_issue_context(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Get the full agent context for an issue: linked spec sections, their acceptance
    criteria, a budgeted/ranked context window, and step-by-step instructions."""
    o, r = _repo(owner, repo)
    return _absolute_urls(_request("GET", f"/repos/{o}/{r}/agent/context", params={"issue_number": issue_number}))


@mcp.tool()
def assemble_context(query: str, budget_tokens: int = 6000, owner: str = "", repo: str = "") -> Any:
    """Retrieve the most relevant, current, trust-ranked context for a free-text task
    query, packed to a token budget. Use when you need background beyond a single issue."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/context/assemble",
                    json={"query": query, "budget_tokens": budget_tokens})


@mcp.tool()
def query_project_data(question: str, owner: str = "", repo: str = "") -> Any:
    """Answer a RELATIONAL/AGGREGATE question about this project's structured graph by generating and
    running a read-only SQL query at runtime — exact counts, attribution and joins that grepping files
    or semantic search can't give. Use this for "which user made which comment, how many, who resolved
    them", "list unresolved review threads", "issues per author", "activity by user last week", etc.

    Scope is this repository; the query is read-only and tenant-isolated. Returns {answer, sql,
    columns, rows, row_count}. (For "what does the spec say / summarize" use assemble_context instead.)"""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/kb/ask", json={"question": question})


# ── tools: graph substrate — impact / coverage / hotspots (atlas #625) ──────────


@mcp.tool()
def graph_impact(document_id: str = "", issue_number: int = 0, section_id: str = "",
                 node_id: str = "", max_depth: int = 6, owner: str = "", repo: str = "") -> Any:
    """Blast radius over the project's knowledge graph — "if we remove/change X, what's affected?".
    Returns the downstream reachable set from a node grouped by type (sections, acceptance criteria,
    tests, …) with a total. Identify X by ONE of document_id / issue_number / section_id / node_id
    (a raw namespaced id). Grounded in the derived graph read-model — if the graph is stale
    (graph_freshness), treat results as possibly out of date."""
    o, r = _repo(owner, repo)
    params = {k: v for k, v in {"document_id": document_id, "issue_number": issue_number or None,
                                "section_id": section_id, "node_id": node_id,
                                "max_depth": max_depth}.items() if v}
    return _request("GET", f"/repos/{o}/{r}/graph/impact", params=params or None)


@mcp.tool()
def graph_coverage(owner: str = "", repo: str = "") -> Any:
    """Structural accountability gaps in this project's graph: acceptance criteria with no test,
    sections with no AC, issues with no PR, decisions with no run. Use to find where the
    spec → code → test chain is broken before claiming work is done."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/graph/coverage")


@mcp.tool()
def graph_hotspots(top_n: int = 10, owner: str = "", repo: str = "") -> Any:
    """The most load-bearing nodes by betweenness centrality — the specs/decisions/components where a
    change ripples widest. Use to spot high-blast-radius areas before touching them."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/graph/hotspots", params={"top_n": top_n})


@mcp.tool()
def graph_freshness(owner: str = "", repo: str = "") -> Any:
    """How current this project's knowledge graph is vs. the freshness SLO. Returns status
    (ok | stale | never | unknown) + staleness. If stale/never, treat graph_impact / graph_coverage /
    graph_hotspots results as possibly out of date."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/graph/freshness")


@mcp.tool()
def graph_dedup(min_docs: int = 2, limit: int = 50, owner: str = "", repo: str = "") -> Any:
    """Suggested near-duplicate glossary terms in this project — the same concept written two ways (an
    acronym vs its expansion like OMS ↔ Order Management System, or a synonym). Returns each pair with a
    canonical label, a confidence, and how many docs mention both (evidence). Detection only — these are
    suggestions for a human to confirm, nothing is merged. min_docs filters to terms used in ≥N docs."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/graph/dedup", params={"min_docs": min_docs, "limit": limit})


@mcp.tool()
def graph_dedup_merge(from_id: str, into_id: str, canonical: str,
                      from_label: str = "", into_label: str = "", owner: str = "", repo: str = "") -> Any:
    """PROPOSE merging two near-duplicate glossary terms (from graph_dedup) into one canonical term. Files a
    human-gated proposal — a PERSON approves it before anything merges; nothing changes on this call.
    from_id/into_id are the term ids graph_dedup returned; canonical is the surviving label (its suggested
    `canonical`). Run graph_dedup first to get the pair. Returns the pending proposal id."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/graph/dedup/merge",
                    json={"from_id": from_id, "into_id": into_id, "canonical": canonical,
                          "from_label": from_label, "into_label": into_label})


@mcp.tool()
def graph_conflicts(min_docs: int = 2, limit: int = 50, owner: str = "", repo: str = "") -> Any:
    """Glossary terms this project DEFINES DIVERGENTLY across documents — one term used with contradictory
    meanings a human must reconcile (the sibling of graph_dedup's duplicate-terms). Returns each with the
    per-doc definitions, a confidence + band (high / needs-review), and a one-line summary of the
    divergence. Detection only — nothing is changed. min_docs filters to terms used in ≥N docs."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/graph/conflicts", params={"min_docs": min_docs, "limit": limit})


@mcp.tool()
def graph_conflict_resolve(term_id: str, canonical_definition: str, label: str = "",
                           owner: str = "", repo: str = "") -> Any:
    """PROPOSE resolving a conflicting-definition term (from graph_conflicts) by declaring its authoritative
    definition. Files a human-gated proposal — a PERSON approves it before it takes effect; nothing changes
    on this call. Once resolved, the term stops being surfaced as a conflict. term_id is from
    graph_conflicts; canonical_definition is the meaning that should win. Returns the pending proposal id."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/graph/conflicts/resolve",
                    json={"term_id": term_id, "canonical_definition": canonical_definition, "label": label})


@mcp.tool()
def graph_ask(question: str, owner: str = "", repo: str = "") -> Any:
    """Ask a natural-language question answered by traversing the project's knowledge graph (not NL→SQL).
    Handles impact ("if we remove X, what's affected?"), provenance ("why does X exist / what led to
    it?"), coverage gaps, and hotspots — it routes the question, runs the traversal, and returns a
    grounded answer with the underlying graph result + citations. Use for structural/dependency/why
    questions; use query_project_data for relational counts and assemble_context for 'what does the
    spec say'."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/graph/ask", json={"question": question})


@mcp.tool()
def get_prior_directions(owner: str = "", repo: str = "", subtypes: str = "steer,interrupt",
                         min_occurrences: int = 1, limit: int = 50, since_days: int = 0) -> Any:
    """Pull the recurring directions humans have already given agents working THIS repo —
    the mid-run course-corrections captured across past runs, ranked by how many sessions
    repeated each. Call this at the START of a task to self-correct up front (e.g. "always
    run the tests before handing off", "use uv not pip") instead of waiting for the human to
    repeat themselves.

    subtypes — comma-separated: steer | interrupt | kickoff. Default steer,interrupt (the
    reusable corrections); add kickoff for opening asks. min_occurrences — 1 returns every
    captured direction (a recent digest), 2+ keeps only the recurring ones. since_days —
    restrict to the trailing N days (0 = all history)."""
    o, r = _repo(owner, repo)
    params: dict = {"subtypes": subtypes, "min_occurrences": min_occurrences, "limit": limit}
    if since_days:
        params["since_days"] = since_days
    return _request("GET", f"/repos/{o}/{r}/context/directions", params=params)


@mcp.tool()
def promote_direction(text: str, title: str = "", scope: str = "repo",
                      owner: str = "", repo: str = "") -> Any:
    """Promote a recurring direction into a durable-knowledge context unit so it becomes
    standing guidance for THIS repo — it then flows through assemble_context / get_issue_context
    for every future run, instead of living only in run telemetry. Use after get_prior_directions
    surfaces a direction worth making permanent (e.g. "always run the tests before handing off").

    scope — 'repo' (local) or 'workspace' (shared across the workspace). Idempotent by title.
    Creating the unit is allowed for agents; a human elevates it to top retrieval authority by
    verifying the document."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/context/directions/promote",
                    json={"text": text, "title": title or None, "scope": scope})


@mcp.tool()
def list_documents(q: str = "", folder_id: str = "", type: str = "",
                   category: str = "", is_template: Optional[bool] = None,
                   include_workspace: bool = True,
                   owner: str = "", repo: str = "") -> Any:
    """List documents you can read: the repo's own plus its workspace's documents (each has
    `scope`: "repo" or "workspace"; pass include_workspace=False for repo docs only). Returns
    id + title + metadata, no body. Use to discover documents to read in full with
    get_document — e.g. specs/PRDs linked to your issue. Workspace documents work with every
    document tool (get/update/draft/publish/labels/stage/references) through this repo.

    Filter by `category` (slug or name, e.g. 'product-spec' / 'Design Doc' — see
    list_document_categories) and/or `is_template` (True for reusable templates only,
    False to exclude them)."""
    o, r = _repo(owner, repo)
    params: dict = {}
    if q:
        params["q"] = q
    if folder_id:
        params["folderId"] = folder_id
    if type:
        params["type"] = type
    if category:
        params["category"] = category
    if is_template is not None:
        params["is_template"] = is_template
    if include_workspace:
        params["include_workspace"] = "true"
    return _request("GET", f"/repos/{o}/{r}/documents", params=params)


@mcp.tool()
def list_document_categories(owner: str = "", repo: str = "") -> Any:
    """List the document categories available in this repo (platform built-ins +
    the workspace's own — e.g. Architecture, Product Spec, Design Doc). Use to pick a
    valid `category` for create_document or to filter list_documents."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/document-categories")


# ── tools: proposals (governance — "agents propose, humans decide") ─────────────


@mcp.tool()
def create_proposal(kind: str, payload: Optional[dict] = None, rationale: str = "",
                    owner: str = "", repo: str = "") -> Any:
    """Propose something for a human to accept/reject — the governed record behind "agents
    propose, humans decide". You (an agent) may CREATE a proposal but NOT decide it; it stays
    `pending` until a human does. Use this instead of acting directly whenever the action needs
    a human's yes.

    kind — one of: decomposition_plan, ac_finalization, roadmap_order, blocker_answer,
      dedup_merge, direction_nomination, template_amendment, measurement_result.
    payload — the typed suggestion. For `decomposition_plan`:
      {"parent_issue_number": <epic #>?, "stories": [{"title": str, "description": str?,
       "spec_section_ids": [<section uuid>, ...]?}, ...]}.
    rationale — why you're proposing it (inspectable by the human).

    On accept, `decomposition_plan` is auto-enacted: the child issues are created and each is
    linked to its spec sections. Scoped to THIS repo."""
    o, r = _repo(owner, repo)
    rid = _repo_id(o, r)
    if isinstance(rid, dict):          # error resolving the repo
        return rid
    return _request("POST", "/proposals", json={
        "kind": kind, "payload": payload, "rationale": rationale or None, "repository_id": rid,
    })


@mcp.tool()
def list_proposals(status: str = "", kind: str = "", limit: int = 50,
                   owner: str = "", repo: str = "") -> Any:
    """List governance proposals for THIS repo, newest first. Filter by status
    (pending | accepted | rejected | expired | superseded) and/or kind. Use to see what's
    awaiting a human decision, or an agent's track record of accepted/rejected proposals."""
    o, r = _repo(owner, repo)
    rid = _repo_id(o, r)
    if isinstance(rid, dict):
        return rid
    params: dict = {"repository_id": rid, "limit": limit}
    if status:
        params["status"] = status
    if kind:
        params["kind"] = kind
    return _request("GET", "/proposals", params=params)


@mcp.tool()
def decide_proposal(proposal_id: str, decision: str, reason: str = "") -> Any:
    """Accept or reject a pending proposal. HUMAN-ONLY (accountability) — an agent key gets
    403 "only a human can decide a proposal"; leave the decision to a person. decision — 'accepted' or 'rejected'. On accept, the proposal is enacted
    (e.g. a decomposition_plan creates its child issues). `reason` is recorded as a training
    signal for the trust ladder."""
    return _request("POST", f"/proposals/{proposal_id}/decide",
                    json={"decision": decision, "reason": reason or None})


@mcp.tool()
def list_skills(owner: str = "", repo: str = "") -> Any:
    """List the reusable skills available to this repo's workspace — each with a name and a
    when-to-use description (NOT the full body). Scan these first; when one is relevant to the
    task, pull its full instructions with get_skill. Skills are human-authored capability
    guides (SKILL.md-style)."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/skills")


@mcp.tool()
def get_skill(slug: str, owner: str = "", repo: str = "") -> Any:
    """Fetch one skill's full body (SKILL.md markdown instructions) by its slug — call after
    list_skills identifies a relevant skill, then follow the returned guidance."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/skills/{slug}")


@mcp.tool()
def get_document(doc_id: str, revision_number: Optional[int] = None,
                 owner: str = "", repo: str = "") -> Any:
    """Fetch a full document by id, including its current revision content (the raw
    text/markdown). Use to read a linked spec/PRD in full when the budgeted context
    window from get_issue_context is not enough for implementation.

    Pass `revision_number` to read that exact published version instead of the live one —
    e.g. the version your issue is pinned to (get_issue_context → linked_specs[].pinned_revision)."""
    o, r = _repo(owner, repo)
    params = {"revision_number": revision_number} if revision_number is not None else None
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}", params=params)


@mcp.tool()
def list_document_revisions(doc_id: str, limit: int = 20, owner: str = "", repo: str = "") -> Any:
    """A document's published versions, newest first: number, summary, author, when, version
    labels (dev/qa/production…) and which one is live. No content — read one with
    get_document(revision_number=…) or compare two with diff_document_revisions."""
    o, r = _repo(owner, repo)
    revs = _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/revisions")
    if isinstance(revs, list):
        revs = [x for x in revs if not (isinstance(x, dict) and x.get("is_draft"))][:max(1, limit)]
    return revs


@mcp.tool()
def diff_document_revisions(doc_id: str, from_revision: int, to_revision: int,
                            owner: str = "", repo: str = "") -> Any:
    """What changed between two published versions of a document: a section summary
    (added / removed / modified headings) plus a unified text diff (cut at a size limit —
    `truncated` tells you). Use it when get_issue_context reports spec_drift."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/revisions/diff",
                    params={"from_revision": from_revision, "to_revision": to_revision})


@mcp.tool()
def claim_issue(issue_number: int, agent_name: str = "", session_id: str = "",
                owner: str = "", repo: str = "") -> Any:
    """Claim an issue to start work. Passes the claim gate and locks the linked spec
    to you so it can't change underneath you while you implement. Starts round 1 with its
    first phase in your hands; on an issue already in a round it takes the phase handed to
    you (same as claim_handoff) and refuses work that is waiting on someone else."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/claim-issue",
                    params={"issue_number": issue_number},
                    json={"agent_name": agent_name or None, "session_id": session_id or None})


@mcp.tool()
def update_acceptance_criterion(bead_id: str, ac_id: str, status: str, evidence: str = "",
                                owner: str = "", repo: str = "") -> Any:
    """Record an acceptance criterion's status. status is one of not_met | met | waived.
    Evidence (a PR URL or test/CI link) is required for met and waived — the close gate
    rejects a 'met' AC that has no evidence."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/update-ac-status",
                    params={"bead_id": bead_id},
                    json={"ac_id": ac_id, "status": status, "evidence": evidence or None})


# NOTE: the pre_close_check and get_section_locks tools were removed — they wrapped the
# Dolt section-lock endpoints retired in the Postgres consolidation. close_work itself
# enforces the AC/staleness close gate (Postgres), so a separate pre-check is redundant.


@mcp.tool()
def close_work(bead_id: str, reason: str = "", owner: str = "", repo: str = "") -> Any:
    """Close a task. The close gate enforces that every linked acceptance criterion is
    met-with-evidence (or waived); on success the spec's readiness advances to done."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/tasks/{bead_id}/close", params={"reason": reason})


@mcp.tool()
def mark_dev_done(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Hand off finished code to the next check — the next phase a person owns or that produces
    something (on a plain track, the person's review). It never jumps past a check. Handing to a
    person sets the board status to 'dev_done'; your claim-lock is released. This is an agent's terminal step: you signal
    the code is complete, but you do NOT close the issue — a human closes it after review.
    Does not flip state or run the close gate. Before calling, make sure every acceptance
    criterion is met-with-evidence and any PR/commit is linked, so the reviewer's queue
    item is complete."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/mark-dev-done",
                    params={"issue_number": issue_number})


@mcp.tool()
def hand_off(issue_number: int, phase: str = "", to: str = "", commit: str = "", artifact_id: str = "",
             pr: int = 0, note: str = "", owner: str = "", repo: str = "") -> Any:
    """Finish your phase of the issue's open round and pass it on — to the next phase by
    default, to its owner (any agent with the phase's role, a named agent, or the accountable
    person). Say what the next phase works from (commit / artifact_id / pr) and anything it
    should know (note). Handing to a person is the review hand-off, same as mark_dev_done:
    open questions from people must be answered first. If the next phase has an auto
    command, it starts the next agent. get_issue_next → round.handoff says whose turn it is.
    Refused (422, with the reason) when you'd skip a person's phase or one that produces
    something, when your phase produces an artifact/check you haven't recorded this round, when
    the next phase requires one not done this round, or when it waits for open subtasks."""
    o, r = _repo(owner, repo)
    body = {k: v for k, v in {"phase": phase, "to": to, "commit": commit, "artifact_id": artifact_id,
                              "pr": pr or None, "note": note}.items() if v}
    return _request("POST", f"/repos/{o}/{r}/agent/hand-off", params={"issue_number": issue_number}, json=body)


@mcp.tool()
def record_check(issue_number: int, kind: str, status: str, summary: str = "", artifact_id: str = "",
                 commit: str = "", ac: str = "", report_artifact_id: str = "", run_id: str = "",
                 owner: str = "", repo: str = "") -> Any:
    """Record a test or verification result on an issue: kind (device_test, unit_tests, e2e, lint, ci,
    manual_qa, ac_verification …), status (pass | fail | error | skipped), what it ran against (the
    build's artifact_id or a commit), a one-line summary, and optionally the acceptance criterion it
    verifies (ac = its id or ref like AC-2) and a report artifact. A pass on an AC marks it met; a fail
    marks it not met. A FAIL in an open round sends the work round again to the agent who implemented
    (or, past the workspace's round limit, asks the accountable person) — so after recording a fail you
    don't hand off; the response says which round opened."""
    o, r = _repo(owner, repo)
    body = {k: v for k, v in {"kind": kind, "status": status, "summary": summary, "artifact_id": artifact_id,
                              "commit": commit, "ac": ac, "report_artifact_id": report_artifact_id,
                              "run_id": run_id}.items() if v}
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/checks", json=body)


@mcp.tool()
def record_artifact(issue_number: int, kind: str, url: str = "", filename: str = "", content_base64: str = "",
                    content_text: str = "", artifact_id: str = "", commit: str = "", pr: int = 0,
                    build_number: int = 0, label: str = "", sha256: str = "", owner: str = "", repo: str = "") -> Any:
    """Record a build or report for the issue's current round, with where it came from — kind (apk, aab,
    ipa, image, preview_url, test_report, screenshot, log, other) and EITHER the file (filename +
    content_base64 for binaries / content_text for text; uploaded for you), an artifact_id you already
    uploaded with attach_artifact, OR a url (a preview deployment). commit defaults to the commit handed
    to your phase; pr, build_number (default: next for this kind on the issue), label and sha256 are
    optional. A newer build of the same kind supersedes the previous one. Hand the next phase the build
    with hand_off(artifact_id=…); testers record_check against it."""
    o, r = _repo(owner, repo)
    if filename and not artifact_id and not url:
        up = attach_artifact(filename=filename, content_text=content_text, content_base64=content_base64,
                             kind="other", issue_number=issue_number, owner=owner, repo=repo)
        if not isinstance(up, dict) or up.get("error"):
            return up
        artifact_id = str(up.get("id") or "")
    body = {k: v for k, v in {"kind": kind, "url": url, "artifact_id": artifact_id, "commit": commit,
                              "pr": pr or None, "build_number": build_number or None, "label": label,
                              "sha256": sha256}.items() if v}
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/builds", json=body)


@mcp.tool()
def list_artifacts(issue_number: int, round: int = 0, owner: str = "", repo: str = "") -> Any:
    """The builds and reports recorded on an issue, newest first (optionally one round): kind, build
    number, round and phase, built from which commit / PR by whom, superseded or not, who read it, and
    the latest check result on it."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/builds", params={"round": round} if round else None)


@mcp.tool()
def read_artifact(issue_number: int, artifact_id: str, owner: str = "", repo: str = "") -> Any:
    """One build or report with how to fetch it (download_url when the store presigns, else
    download_path on the API). Logged as read — the build shows who fetched it."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/builds/{artifact_id}")


@mcp.tool()
def list_checks(issue_number: int, round: int = 0, owner: str = "", repo: str = "") -> Any:
    """The checks recorded on an issue, newest first (optionally one round): kind, status, what they ran
    against, who ran them, the AC each verifies, and which round a failure opened."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/checks", params={"round": round} if round else None)


@mcp.tool()
def claim_handoff(issue_number: int, agent_name: str = "", session_id: str = "",
                  owner: str = "", repo: str = "") -> Any:
    """Take the hand-off waiting for you — or for your agent role — in an issue's open round
    (e.g. Build APK handed to the builder role). Locks the issue to you until you hand_off or
    release_claim. Fails when the round is waiting on someone else."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/claim-handoff",
                    params={"issue_number": issue_number},
                    json={"agent_name": agent_name or None, "session_id": session_id or None})


@mcp.tool()
def report_blocker(issue_number: int, reason: str, owner: str = "", repo: str = "") -> Any:
    """Report that the spec is inadequate to implement. Reverts each in-flight linked
    spec to needs_rework, unlocks it for the PM, releases your claim, and records the
    reason on the spec's review history."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/report-blocker",
                    params={"issue_number": issue_number}, json={"reason": reason})


@mcp.tool()
def update_section_status(section_id: str, status: str, linked_pr_url: str = "",
                          owner: str = "", repo: str = "") -> Any:
    """Update a spec section's implementation status (e.g. not_started, in_progress,
    implemented, reviewed), optionally attaching the PR that implements it."""
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/agent/sections/{section_id}/status",
                    json={"status": status, "linked_pr_url": linked_pr_url or None})


# ── agent work journal: plan, progress, feedback, questions, subtasks ─────────────


@mcp.tool()
def set_plan(issue_number: int, steps: list, expected_version: Optional[int] = None,
             owner: str = "", repo: str = "") -> Any:
    """Write (or rewrite) your plan for an issue: an ordered list of steps. Each step is a title
    string or {"title", "detail"?, "status"?} (status: pending | doing | done | skipped).
    Re-planning keeps the status of steps whose title is unchanged. Pass expected_version (from
    get_plan) to avoid overwriting someone else's change. You must hold (claim) or be assigned
    the issue. People see the plan, with a progress bar, at the top of the issue."""
    o, r = _repo(owner, repo)
    norm = [s if isinstance(s, dict) else {"title": str(s)} for s in (steps or [])]
    return _request("PUT", f"/repos/{o}/{r}/issues/{issue_number}/plan",
                    json={"steps": norm, "expected_version": expected_version})


@mcp.tool()
def update_plan_step(issue_number: int, step: str, status: str = "", title: str = "", detail: str = "",
                     owner: str = "", repo: str = "") -> Any:
    """Update one plan step — by position (1, 2, …), id or title. status: pending | doing | done |
    skipped. Mark steps doing/done as you go so people can follow along."""
    o, r = _repo(owner, repo)
    body = {k: v for k, v in {"status": status, "title": title, "detail": detail}.items() if v}
    return _request("PATCH", f"/repos/{o}/{r}/issues/{issue_number}/plan/steps/{step}", json=body)


@mcp.tool()
def get_plan(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """The issue's plan for the round that is open: `steps` with status, `version`, a done/total `rollup`
    and `round` (its number and goal). Each round has its own plan: when a round ends its plan is saved and
    the next round starts with only the steps that were not finished (a step you were "doing" goes back to
    pending), so re-read the plan when a new round opens. `earlier_rounds` (newest first) holds what each
    earlier round's plan finished, read-only — start there in round 2 or later to see what is already done."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/plan")


@mcp.tool()
def post_progress(issue_number: int, summary: str, step: str = "", percent: Optional[int] = None,
                  run_id: str = "", client_key: str = "", owner: str = "", repo: str = "") -> Any:
    """Post a short progress update on an issue — post often (what you just did / are doing now).
    `step` (position, id or title) ties it to a plan step and marks a pending step as doing.
    `client_key` makes retries safe (same key = one update). Progress updates don't notify anyone;
    the issue page shows the latest one at the top and folds older ones."""
    o, r = _repo(owner, repo)
    body = {"summary": summary, "step": step or None, "percent": percent,
            "run_id": run_id or None, "client_key": client_key or None}
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/progress", json=body)


@mcp.tool()
def get_feedback(issue_number: int, peek: bool = False, owner: str = "", repo: str = "") -> Any:
    """What people said on the issue since you last checked: their comments (incl. comments on
    plan steps), answers to your questions, and review decisions on the linked specs — oldest
    first. Each call moves your read position (peek=True doesn't). Check it between steps.
    Also ``feedback_items``: every remark still to deal with (open or needs more), each with what
    it's about (a build, an AC, file + line, general), its type (blocker / should / nit by default,
    or one your workspace added — ``severity`` holds the type's key; ``type`` says what it does) and
    the round it was given in, plus ``feedback_summary`` ("3 of 4 addressed · 1 blocker open") and
    ``feedback_types`` (the types you can give). A person can attach files to a note: each item's
    ``attachments`` lists them (name, size, ``url``); a .md or .txt file also carries its ``text``
    (``text_truncated`` when cut, ``text_omitted`` when it is too big to inline — download the
    ``url`` then). Read them before you start. Fix the items, then address_feedback(item_id, …)
    each one."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/feedback",
                    params={"peek": "true"} if peek else None)


@mcp.tool()
def mark_feedback_addressed(issue_number: int, comment_id: str, note: str = "",
                            owner: str = "", repo: str = "") -> Any:
    """Mark a comment as dealt with (shown as "Addressed" on the issue); it becomes an addressed
    feedback item. An optional note is posted as a reply. For feedback items prefer
    address_feedback, which records what resolved it."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/feedback/{comment_id}/addressed",
                    json={"note": note or None})


@mcp.tool()
def address_feedback(issue_number: int, item_id: str, status: str = "addressed", commit: str = "", pr: int = 0,
                     artifact_id: str = "", note: str = "", owner: str = "", repo: str = "") -> Any:
    """Close a feedback item from get_feedback's feedback_items: status "addressed" with what
    resolved it (commit, pr and/or the artifact_id of the build with the fix), or "wont_fix" with a
    note saying why. You can't drop a type marked "only a person can drop it" (a blocker, by
    default) — ask the accountable person instead. Shown on the
    issue as "addressed in round N by you · <commit>"."""
    o, r = _repo(owner, repo)
    body = {k: v for k, v in {"status": status, "commit": commit, "pr": pr or None, "artifact_id": artifact_id,
                              "note": note}.items() if v}
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/feedback-items/{item_id}/address", json=body)


@mcp.tool()
def add_feedback(issue_number: int, body: str, severity: str = "should", artifact_id: str = "", ac: str = "",
                 file: str = "", line: int = 0, owner: str = "", repo: str = "") -> Any:
    """Give feedback on an issue's work as a tracked item: what should change (body), how much it
    matters (severity: a feedback type's key — blocker / should / nit by default, or one your
    workspace added; get_feedback lists them in ``feedback_types``) and what it's about — a build
    (artifact_id), an acceptance criterion (ac, e.g. "AC-2"), a place in the code (file + line), or
    nothing for general. A type that blocks closing keeps the issue from done while it's open. Your
    notes never send the work back — only a person's do. Whoever works the issue sees it in
    get_feedback and addresses it."""
    o, r = _repo(owner, repo)
    payload = {k: v for k, v in {"body": body, "severity": severity, "artifact_id": artifact_id, "ac": ac,
                                 "file": file, "line": line or None}.items() if v}
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/feedback-items", json=payload)


@mcp.tool()
def ask_question(issue_number: int, question: str, options: Optional[list] = None, allow_other: bool = True,
                 notify: str = "", owner: str = "", repo: str = "") -> Any:
    """Ask a person a question on the issue when you need a decision. Give 2–5 `options` (they
    answer with one click; allow_other lets them write their own). The issue goes to status
    'waiting' and the question lands in the person's inbox — `notify` (username), else the human
    assignee, the issue author, or the repo owner. Their answer arrives in get_feedback. Only
    people answer questions."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/questions",
                    json={"question": question, "options": options or [], "allow_other": allow_other,
                          "notify": notify or None})


@mcp.tool()
def list_questions(issue_number: int, status: str = "", direction: str = "", owner: str = "", repo: str = "") -> Any:
    """Questions on an issue, each with its answers and follow-ups threaded in order, plus counts.
    status: open | answered | needs_more | resolved. direction: to_agent (people asking you) |
    to_person (your questions to people). Answer people's open / needs_more questions with
    answer_question — open ones block mark_dev_done."""
    o, r = _repo(owner, repo)
    params = {k: v for k, v in {"status": status, "direction": direction}.items() if v}
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/questions", params=params or None)


@mcp.tool()
def answer_question(issue_number: int, question_id: str, answer: str, owner: str = "", repo: str = "") -> Any:
    """Answer a question a person asked you on the issue. The answer is attached to that question
    and it becomes 'answered'; the person then accepts it (resolved) or asks a follow-up (it comes
    back to you as needs_more, in get_feedback). Answer each question separately."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/questions/{question_id}/answer",
                    json={"text": answer})


def _absolute_urls(result: Any) -> Any:
    """File links from Atlas are relative download paths (they log the read); make them absolute so the
    agent can fetch them with its API key."""
    def fix(d):
        if isinstance(d, dict):
            u = d.get("url")
            if isinstance(u, str) and u.startswith("/api/"):
                d["url"] = f"{API_URL}{u}"
            for v in d.values():
                if isinstance(v, (dict, list)):
                    fix(v)
        elif isinstance(d, list):
            for v in d:
                fix(v)
    fix(result)
    return result


@mcp.tool()
def list_issue_files(issue_number: int, include_history: bool = False, owner: str = "", repo: str = "") -> Any:
    """The issue's input files — by default only the CURRENT version of each (superseded and
    deprecated versions left out): name, version, note, uploader, date, size, sha256 and an id.
    include_history adds every older/deprecated version with its status. changed_since_last_look
    lists new versions and deprecations since you last called this, so you only re-read what changed."""
    o, r = _repo(owner, repo)
    return _absolute_urls(_request("GET", f"/repos/{o}/{r}/issues/{issue_number}/files",
                                   params={"include_history": "true"} if include_history else None))


@mcp.tool()
def read_issue_file(issue_number: int, file_id: str, owner: str = "", repo: str = "") -> Any:
    """Read one issue file: a text file's content comes back inline (up to 200 KB), anything else as a
    download link (send your API key; the download is logged too). The read is logged — when you link
    a PR / commit or mark dev done, Atlas records which file versions you read."""
    o, r = _repo(owner, repo)
    return _absolute_urls(_request("GET", f"/repos/{o}/{r}/issues/{issue_number}/files/{file_id}/read"))


@mcp.tool()
def get_issue_next(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Whose turn it is on an issue and for what — the same derived view people see: the open round
    (``round``: its number, goal, each phase's state and who has it, and the open ``handoff`` — pending
    for its owner or claimed by whoever works it), earlier rounds, a to-do ledger where every line is
    tagged with its owner (you / a person / an agent / nobody), what must be true before it can close,
    and who is accountable. Check it to know whether the next move is yours."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/next")


@mcp.tool()
def get_issue_team(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """For a lead agent: the state of every subtask of an issue — who's on it, plan step, latest
    progress, whether it's waiting on a person, blocked or stuck (no update for 30 min), and its PRs —
    plus a rollup. Use it to coordinate several agents working one parent issue."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/team")


@mcp.tool()
def create_subtasks(issue_number: int, items: list, inherit: bool = True,
                    owner: str = "", repo: str = "") -> Any:
    """Split an issue into subtasks in one call (up to 50). Each item is a title string or
    {"title", "body"?, "type"?, "priority"?, "key"?, "assignee"?, "track"?, "phases"?}. ``assignee`` (a username) routes the
    subtask: an agent assignee reserves it — other agents won't see or claim it. ``track`` (a track key, e.g.
    "mobile") and ``phases`` (a list of {"key", "label", "owner", "produces"?}) set the subtask's phases; without
    a track it takes the parent's. Safe to repeat: an item whose `key` already
    exists, or whose title matches an open subtask, comes back under `existing` instead of being
    created again. With inherit, subtasks get the parent's spec link, release, milestone and
    labels. Sends one notification for the whole batch."""
    o, r = _repo(owner, repo)
    norm = [i if isinstance(i, dict) else {"title": str(i)} for i in (items or [])]
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/subtasks",
                    json={"items": norm, "inherit": inherit})


@mcp.tool()
def save_carryover(issue_number: int, summary: str, next_steps: str = "",
                   owner: str = "", repo: str = "") -> Any:
    """Save a session carryover for an issue — a short handoff so the NEXT session picks up
    where you left off instead of restarting cold. Call it at the END of your work on an
    issue. summary = what changed / decisions / open questions; next_steps = what to do next.
    The latest carryovers surface automatically in get_issue_context for that issue."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/carryover",
                    json={"summary": summary, "next_steps": next_steps or None})


@mcp.tool()
def set_parent(issue_number: int, parent_issue_number: int = 0, owner: str = "", repo: str = "") -> Any:
    """Set (or clear) an issue's parent — reparent an existing issue under an epic/parent
    (e.g. move a task under an epic after it was created). parent_issue_number=0 detaches it
    to top-level. Single-parent: any existing parent is replaced. Cycles/self-parent are
    rejected. Unlike create_task's parent_task_id (create-time only), this works on existing issues."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/parent",
                    json={"parent_issue_number": parent_issue_number or None})


@mcp.tool()
def link_issues(issue_number: int, target_issue_number: int, type: str = "related",
                owner: str = "", repo: str = "") -> Any:
    """Link two issues. type: 'related' (undirected see-also / related-work — use for
    duplicates, follow-ups, cross-references), 'blocks' (THIS issue blocks the target), or
    'parent' (the TARGET becomes this issue's parent). Organizing action; self-links and
    cycles are rejected. Use get_issue_links to read an issue's existing links first."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/links",
                    json={"target_issue_number": target_issue_number, "type": type})


@mcp.tool()
def get_issue_links(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Read everything linked to an issue: what it blocks / is blocked by, its parent /
    children, and related (see-also) issues. Call before linking to avoid duplicate links."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/links")


@mcp.tool()
def find_similar_issues(issue_number: int = 0, title: str = "", body: str = "",
                        top_k: int = 5, owner: str = "", repo: str = "") -> Any:
    """Find possible-duplicate / related issues by semantic similarity (suggest-only —
    creates no links). Pass an existing issue_number, OR a title (+ optional body) to check
    a DRAFT before filing it. Use at the START of creating an issue to avoid duplicates,
    then link_issues(type='related') if it's a match. Empty when embeddings are unavailable."""
    o, r = _repo(owner, repo)
    if issue_number:
        return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/similar",
                        params={"top_k": top_k})
    return _request("POST", f"/repos/{o}/{r}/issues/similar",
                    json={"title": title, "body": body, "top_k": top_k})


@mcp.tool()
def create_spec_section(doc_id: str, title: str, content: str = "", position: int = 0,
                        assigned_agent: str = "", owner: str = "", repo: str = "") -> Any:
    """Draft a section on a spec document. Use while authoring/decomposing a spec into
    implementable parts. Allowed only while the spec is still unapproved (readiness
    draft/needs_rework) and unlocked — once a human approves (-> agent_ready) or locks it,
    the structure is frozen (403/409). Approving the spec, waiving ACs, and force-unlock
    remain human-only. Returns the created section."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/documents/{doc_id}/sections",
                    json={"title": title, "content": content, "position": position,
                          "assigned_agent": assigned_agent or None})


@mcp.tool()
def create_acceptance_criterion(section_id: str, description: str, category: str = "functional",
                                position: int = 0, verification_method: str = "",
                                owner: str = "", repo: str = "") -> Any:
    """Draft an acceptance criterion on a spec section. category is one of
    functional | performance | security | ux. verification_method is 'manual' (default/omit)
    or 'automated:<test_ref>'. Same draft-stage/lock gate as create_spec_section. This
    CREATES the criterion; use update_acceptance_criterion to later mark it met/waived with
    evidence. Returns the created AC (including its stable ref, e.g. 'AC-3')."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/sections/{section_id}/acceptance-criteria",
                    json={"description": description, "category": category, "position": position,
                          "verification_method": verification_method or None})


@mcp.tool()
def delete_acceptance_criterion(section_id: str, ac_id: str,
                                owner: str = "", repo: str = "") -> Any:
    """Delete an acceptance criterion from a spec section. Use to remove a wrong or redundant
    criterion while authoring/refining a spec. `ac_id` is the AC's id (from get_document, which
    returns each section's ACs, or from create_acceptance_criterion). Same draft-stage/lock gate
    as create_acceptance_criterion — allowed only while the spec is unapproved (readiness
    draft/needs_rework) and unlocked (403/409 otherwise). To instead mark an AC met/waived rather
    than remove it, use update_acceptance_criterion; waiving on an approved spec stays human-only."""
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/agent/sections/{section_id}/acceptance-criteria/{ac_id}")


@mcp.tool()
def link_pull_request(issue_number: int, pr_number: int, pr_url: str, title: str,
                      state: str = "open", author: str = "", branch: str = "",
                      owner: str = "", repo: str = "") -> Any:
    """Attach a pull request to an issue. Works for ANY issue — unlike a spec section's
    linked_pr_url, this needs no spec/section, so use it to record the PR that implements
    the work. state is one of open | closed | merged. Records a 'pr_linked' activity
    event so the link surfaces on the issue's timeline."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/prs",
                    json={"github_pr_number": pr_number, "github_pr_url": pr_url,
                          "title": title, "state": state,
                          "author": author or None, "branch": branch or None})


@mcp.tool()
def link_commit(issue_number: int, commit_sha: str, message: str = "", author: str = "",
                commit_url: str = "", branch: str = "", pr_number: int = 0,
                owner: str = "", repo: str = "") -> Any:
    """Attach a git commit to an issue — record the commit(s) that implement the work.
    Idempotent: re-linking the same sha updates the existing link rather than duplicating
    it. Records a 'commit_linked' activity event so the link surfaces on the issue's
    timeline. pass pr_number to associate the commit with the PR that carried it."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/commits",
                    json={"commit_sha": commit_sha, "message": message or None,
                          "author": author or None, "commit_url": commit_url or None,
                          "branch": branch or None, "pr_number": pr_number or None})


@mcp.tool()
def update_issue(issue_number: int, state: str = "", priority: str = "",
                 title: str = "", body: str = "", type: str = "",
                 labels: Optional[list[str]] = None, add_labels: Optional[list[str]] = None,
                 remove_labels: Optional[list[str]] = None, assignees: Optional[list[str]] = None,
                 milestone: str = "", release: str = "", groups: Optional[list[str]] = None,
                 expected_version: Optional[int] = None, owner: str = "", repo: str = "") -> Any:
    """Update an issue's fields. Only the fields you pass change.

    - state: 'open' | 'closed' (the only two states). Closing is gated (acceptance criteria, and an
      agent must hold the issue lock) — prefer close_work. Board progress (in progress, blocked,
      dev done) moves via claim_issue, report_blocker and mark_dev_done, not state.
    - priority: critical | high | normal | low ('urgent' is accepted as critical). type: task | bug | feature | epic | chore | ticket.
    - labels REPLACES the label set; add_labels / remove_labels adjust it. assignees REPLACES the
      assignees (usernames). milestone (title), release (name), groups (names or paths).
    - expected_version: optimistic concurrency — refused (409) if the issue changed meanwhile.

    Names are resolved strictly: if any label / user / milestone / release / group doesn't exist,
    NOTHING is changed and the error lists the unknown names. Transition gates return their reason."""
    o, r = _repo(owner, repo)
    payload: dict = {"state": state or None, "priority": priority or None, "title": title or None,
                     "body": body or None, "type": type or None, "expected_version": expected_version}
    unknown: dict = {}
    if labels is not None or add_labels or remove_labels:
        all_labels = _listing(_request("GET", f"/repos/{o}/{r}/issues/labels"), "labels")
        if labels is not None:
            payload["label_ids"], unknown["labels"] = _resolve(all_labels, labels, ("name",))
        else:
            cur = _request("GET", f"/repos/{o}/{r}/issues/{issue_number}")
            cur_ids = [l.get("id") for l in (cur.get("labels") or [])] if isinstance(cur, dict) else []
            add_ids, unk_add = _resolve(all_labels, add_labels, ("name",))
            rm_ids, unk_rm = _resolve(all_labels, remove_labels, ("name",))
            unknown["labels"] = unk_add + unk_rm
            payload["label_ids"] = [i for i in dict.fromkeys(cur_ids + add_ids) if i not in set(rm_ids)]
    if assignees is not None:
        members = _request("GET", f"/repos/{o}/{r}/members")
        payload["assignee_ids"], unknown["assignees"] = _resolve(members, assignees, ("username",))
    if milestone:
        ids, unknown["milestone"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/issues/milestones"), "milestones"),
                                             [milestone], ("title", "name"))
        payload["milestone_id"] = ids[0] if ids else None
    if release:
        ids, unknown["release"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/releases"), "releases"),
                                           [release], ("name",))
        payload["release_id"] = ids[0] if ids else None
    if groups is not None:
        payload["group_ids"], unknown["groups"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/groups"), "groups"),
                                                           groups, ("name", "path"))
    err = _unknown_error(**unknown)
    if err:
        return err
    return _request("PATCH", f"/repos/{o}/{r}/issues/{issue_number}", json=payload)


@mcp.tool()
def add_comment(issue_number: int, body: str, owner: str = "", repo: str = "") -> Any:
    """Leave a comment / progress note on an issue (visible to human overseers on the
    issue timeline). Use to record rationale, status, or a hand-off note."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/comments",
                    json={"body": body})


@mcp.tool()
def list_issues(state: str = "", status: str = "", labels: str = "", milestone: str = "",
                release: str = "", search: str = "", limit: int = 50,
                owner: str = "", repo: str = "") -> Any:
    """Query issues by filter — for discovery/dedup/cross-reference beyond the ready-queue.

    state: open | closed | all. status: board status (e.g. dev_done | in_progress |
    blocked) — orthogonal to state, so status='dev_done' surfaces the agent-finished
    review queue (still open, awaiting human close). labels: comma-separated label names.
    milestone/release: by name. search: free-text over title/body. Returns a page of
    issues (id, number, title, state, priority, ...). Use get_issue for one,
    get_issue_context to start work."""
    o, r = _repo(owner, repo)
    params: dict = {"limit": limit}
    if state:
        params["state"] = state
    if status:
        params["status"] = status
    if milestone:
        params["milestone"] = milestone
    if release:
        params["release"] = release
    if search:
        params["search"] = search
    # labels is a repeated query param; pass a list so httpx emits ?labels=a&labels=b
    label_list = [x.strip() for x in labels.split(",") if x.strip()] if labels else None
    if label_list:
        params["labels"] = label_list
    return _request("GET", f"/repos/{o}/{r}/issues", params=params)


@mcp.tool()
def search_code(query: str, limit: int = 10, owner: str = "", repo: str = "") -> Any:
    """Hybrid (semantic + keyword) search over the repo's indexed source code. Returns
    ranked snippets with file path + nearest symbol — use to locate WHERE functional work
    lands before planning/implementing. The index is built via code-index/reindex."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/code-index/search",
                    params={"q": query, "limit": limit})


@mcp.tool()
def reindex_code(owner: str = "", repo: str = "") -> Any:
    """Build/refresh the repo's code index (repo owner only, signed in as a human — an agent key gets
    401; ask the owner to reindex from the web app). Runs in background. Requires the
    GitHub App connected + the repo linked. Unchanged files are skipped by hash."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/code-index/reindex")


@mcp.tool()
def get_issue(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Fetch a single issue by number (lightweight — title/state/priority/labels/etc.).
    Includes hierarchy edges: ``parent`` (the epic/parent it rolls up to, or null) and
    ``children`` (its direct sub-issues) — each a {id, number, title, type, state} ref.
    For full working context (spec, ACs, tech stack) use get_issue_context instead."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}")


@mcp.tool()
def add_dependency(issue_number: int, depends_on: str, owner: str = "", repo: str = "") -> Any:
    """Record that this issue is BLOCKED BY another — a 'blocks' edge so the ready-queue
    orders work correctly (a blocked issue stays hidden until its blocker closes). Use when
    decomposing a release into an ordered plan. ``depends_on`` is the blocker's issue number
    (or external_ref). Cycles and self-edges are rejected (400)."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/tasks/{issue_number}/dependency",
                    json={"depends_on": depends_on})


# ── tools: run lifecycle (fleet participation + liveness) ──────────────────────

@mcp.tool()
def open_run(session_id: str, agent_name: str = "", model: str = "", owner: str = "",
             repo: str = "", issue_number: int = 0, git_branch: str = "",
             git_commit: str = "") -> Any:
    """Open an agent RUN for this session so the work shows up in the live fleet and is
    covered by liveness/stale-reaping. Idempotent per session_id. Optionally correlate the
    run to a task (owner/repo/issue_number). Call heartbeat_run periodically and close_run
    when done. Returns the run (use its id for heartbeat/close)."""
    o, r = _repo(owner, repo) if (owner or repo) else ("", "")
    return _request("POST", "/runs/open", json={
        "session_id": session_id, "agent_name": agent_name or None, "model": model or None,
        "owner": o or None, "repo": r or None,
        "issue_number": issue_number or None,
        "git_branch": git_branch or None, "git_commit": git_commit or None,
    })


@mcp.tool()
def heartbeat_run(run_id: str) -> Any:
    """Liveness ping for a run — bumps last_seen so the reaper doesn't mark it stale.
    Cheap and idempotent; call on a short interval during long-running work."""
    return _request("POST", f"/runs/{run_id}/heartbeat")


@mcp.tool()
def close_run(run_id: str, status: str = "completed", outcome: str = "") -> Any:
    """Close a run when work finishes. status is one of completed | failed | aborted."""
    return _request("POST", f"/runs/{run_id}/close",
                    json={"status": status or "completed", "outcome": outcome or None})


_PRIORITY_ENUM = {0: "critical", 1: "high", 2: "normal", 3: "low", 4: "low"}


def _match_ids(items: Any, wanted: Optional[list], keys: tuple) -> list:
    """Map wanted names to ids from `items` (a list of dicts), matching any of `keys`
    case-insensitively. Unmatched names are skipped (best-effort resolution)."""
    if not wanted:
        return []
    index: dict = {}
    for it in (items if isinstance(items, list) else []):
        if not isinstance(it, dict):
            continue
        for k in keys:
            v = it.get(k)
            if v:
                index[str(v).strip().lower()] = it.get("id")
    return [index[str(w).strip().lower()] for w in wanted if str(w).strip().lower() in index]


def _resolve(items: Any, wanted: Optional[list], keys: tuple) -> tuple[list, list]:
    """Like _match_ids but STRICT: returns (ids, unknown_names) so callers can refuse instead of
    silently dropping a name that doesn't exist."""
    if not wanted:
        return [], []
    if isinstance(items, dict) and items.get("error"):
        return [], [str(w) for w in wanted]
    ids = _match_ids(items, wanted, keys)
    known = set()
    for it in (items if isinstance(items, list) else []):
        if isinstance(it, dict):
            known.update(str(it.get(k)).strip().lower() for k in keys if it.get(k))
    unknown = [str(w) for w in wanted if str(w).strip().lower() not in known]
    return ids, unknown


def _listing(resp: Any, key: str) -> Any:
    return resp.get(key) if isinstance(resp, dict) and key in resp else resp


def _unknown_error(**unknown: list) -> Optional[dict]:
    bad = {k: v for k, v in unknown.items() if v}
    if not bad:
        return None
    msg = "; ".join(f"unknown {k}: {', '.join(v)}" for k, v in bad.items())
    return {"error": True, "status": 422, "detail": bad, "message": msg + " (nothing was changed)"}


@mcp.tool()
def create_task(
    title: str,
    description: str = "",
    priority: int = 2,
    task_type: str = "task",
    parent_task_id: str = "",
    external_ref: str = "",
    spec_id: str = "",
    labels: Optional[list[str]] = None,
    assignees: Optional[list[str]] = None,
    milestone: str = "",
    release: str = "",
    groups: Optional[list[str]] = None,
    key: str = "",
    owner: str = "",
    repo: str = "",
) -> Any:
    """Create a new task/issue — e.g. a bug, sub-task, or decomposed work item discovered
    while implementing. The created issue is recorded as agent-created (created_via='agent').
    `key` makes it safe to retry: if an issue with that key already exists in the repo it is
    returned (existing=true) instead of creating a duplicate. For many subtasks at once use
    create_subtasks.

    priority: 0=critical, 1=high, 2=normal, 3=low, 4=backlog (low).
    task_type: task | bug | feature | epic | chore | ticket.
    parent_task_id: parent issue (number, ref or id). spec_id: a document to bind as the issue's
    PRIMARY spec (its acceptance criteria gate closing).
    Rich fields — labels (names), assignees (usernames), milestone (title), release (name; created if
    new), groups (names or paths) — are resolved strictly: an unknown label/user/milestone/group
    creates NOTHING and the error lists the unknown names. Every field applies in every mode."""
    o, r = _repo(owner, repo)
    if labels or assignees or milestone or release or groups:
        unknown: dict = {}
        label_ids, unknown["labels"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/issues/labels"), "labels"),
                                                labels, ("name",))
        assignee_ids, unknown["assignees"] = _resolve(_request("GET", f"/repos/{o}/{r}/members"), assignees, ("username",))
        ms_ids, unknown["milestone"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/issues/milestones"), "milestones"),
                                                [milestone] if milestone else None, ("title", "name"))
        group_ids, unknown["groups"] = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/groups"), "groups"),
                                                groups, ("name", "path"))
        err = _unknown_error(**unknown)
        if err:
            return err
        # Resolve the release by name; if it doesn't exist yet, create it so the
        # issue is actually attached (previously an unknown name was silently dropped).
        release_id = None
        if release:
            rel_ids, _ = _resolve(_listing(_request("GET", f"/repos/{o}/{r}/releases"), "releases"), [release], ("name",))
            release_id = rel_ids[0] if rel_ids else None
            if not release_id:
                created = _request("POST", f"/repos/{o}/{r}/releases", json={"name": release})
                release_id = created.get("id") if isinstance(created, dict) else None
        result = _request("POST", f"/repos/{o}/{r}/issues", json={
            "title": title,
            "body": description or None,
            "priority": _PRIORITY_ENUM.get(priority, "normal"),
            "type": task_type or None,
            "label_ids": label_ids,
            "assignee_ids": assignee_ids,
            "milestone_id": ms_ids[0] if ms_ids else None,
            "release_id": release_id,
            "group_ids": group_ids,
            "creation_key": key or None,
        })
        number = result.get("number") if isinstance(result, dict) and not result.get("error") else None
        if number is not None and parent_task_id:
            if str(parent_task_id).isdigit():
                result["parent"] = _request("POST", f"/repos/{o}/{r}/issues/{number}/parent",
                                            json={"parent_issue_number": int(parent_task_id)})
            else:
                result["parent"] = {"error": True, "message": "parent_task_id must be an issue number with rich fields; use set_parent"}
    else:
        result = _request("POST", f"/repos/{o}/{r}/tasks/create", json={
            "title": title,
            "description": description,
            "priority": priority,
            "bead_type": task_type,
            "parent_bead_id": parent_task_id or None,
            "external_ref": external_ref or None,
            "creation_key": key or None,
        })
        number = result.get("issue_number") if isinstance(result, dict) and not result.get("error") else None
    if number is not None and spec_id:
        result["spec_link"] = _request("POST", f"/repos/{o}/{r}/issues/{number}/documents/{spec_id}",
                                       params={"primary": "true"})
    return result


@mcp.tool()
def list_releases(state: str = "all", owner: str = "", repo: str = "") -> Any:
    """List releases in a repository, with issue counts and progress per release.

    state: all | planned | in_progress | released | cancelled. Returns {releases, total}.
    """
    o, r = _repo(owner, repo)
    params = {"state": state} if state and state != "all" else None
    return _request("GET", f"/repos/{o}/{r}/releases", params=params)


@mcp.tool()
def create_release(
    name: str = "",
    description: str = "",
    target_date: str = "",
    spec_document_id: str = "",
    owner: str = "",
    repo: str = "",
) -> Any:
    """Create a release (a planning container that groups issues).

    Pass spec_document_id to create the release FROM a spec: the release name falls back
    to the spec's title (so `name` is optional then), the spec's section-linked issues are
    attached as the release's scope, and the spec document is linked as the release's
    reference. Otherwise pass a name to create an empty release.

    target_date is an optional ISO-8601 datetime. Release names are unique per repo —
    creating an existing name returns a 409. Agents may create releases; SHIPPING a
    release (marking it released) remains a human-only action. Returns the created release.
    """
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/releases", json={
        "name": name or None,
        "description": description or None,
        "target_date": target_date or None,
        "spec_document_id": spec_document_id or None,
    })


@mcp.tool()
def attach_issue_to_release(
    issue_number: int,
    release: str,
    owner: str = "",
    repo: str = "",
) -> Any:
    """Group an issue under a release. ``release`` is the release NAME (resolved against
    this repo); if it doesn't exist yet it is created. Use to organize issues into a
    release after the fact. Returns {status, issue_number, release_id}.
    """
    o, r = _repo(owner, repo)
    rel_resp = _request("GET", f"/repos/{o}/{r}/releases")
    release_id = next(iter(_match_ids(
        (rel_resp or {}).get("releases") if isinstance(rel_resp, dict) else rel_resp,
        [release], ("name",))), None)
    if not release_id:
        created = _request("POST", f"/repos/{o}/{r}/releases", json={"name": release})
        if isinstance(created, dict) and created.get("error"):
            return created
        release_id = created.get("id") if isinstance(created, dict) else None
    if not release_id:
        return {"error": True, "detail": f"Could not resolve or create release '{release}'"}
    return _request("POST", f"/repos/{o}/{r}/releases/{release_id}/issues", json={
        "issue_number": issue_number,
    })


# ── milestones: the delivery unit (issues fixed + artifacts released) ───────────

@mcp.tool()
def create_milestone(
    title: str,
    description: str = "",
    due_date: str = "",
    release_id: str = "",
    is_sprint: bool = False,
    owner: str = "",
    repo: str = "",
) -> Any:
    """Create a milestone — the delivery unit that groups the issues fixed and the artifacts
    released for a shippable increment. Pass ``release_id`` to create it under a release (so a
    release rolls up into milestones). ``due_date`` is optional ISO-8601; ``is_sprint=True`` marks
    it a time-boxed sprint. Returns the created milestone (incl. its id). Attach issues with
    ``attach_issue_to_milestone`` and build artifacts with ``attach_artifact(milestone_id=...)``.
    """
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/milestones", json={
        "title": title,
        "description": description or None,
        "due_date": due_date or None,
        "release_id": release_id or None,
        "is_sprint": True if is_sprint else None,
    })


@mcp.tool()
def attach_issue_to_milestone(
    issue_number: int,
    milestone_id: str,
    owner: str = "",
    repo: str = "",
) -> Any:
    """Attach an issue to a milestone (the issue is 'fixed in' this milestone once closed). A
    milestone's closed issues are its fixed set. Returns the updated issue.
    """
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/issues/{issue_number}", json={
        "milestone_id": milestone_id,
    })


@mcp.tool()
def get_milestone_rollup(
    milestone_id: str,
    owner: str = "",
    repo: str = "",
) -> Any:
    """What shipped against a milestone: the released artifacts + the attached issues with their
    state (closed = fixed). Use to see 'which issues were fixed in this build'. Returns
    {milestone, issue_count, fixed_count, issues:[{number,title,state}], artifacts:[...]}.
    """
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/milestones/{milestone_id}/rollup")


# ── artifacts & documents: agent uploads ───────────────────────────────────────

_KIND_BY_EXT = {
    "apk": ("apk", "android"), "aab": ("aab", "android"), "ipa": ("binary", "ios"),
    "zip": ("archive", ""), "tar": ("archive", ""), "gz": ("archive", ""), "tgz": ("archive", ""),
    "bin": ("binary", ""), "exe": ("binary", ""), "dmg": ("binary", ""), "app": ("binary", ""),
}


def _upload_target(upload_url: str, is_presigned: bool) -> str:
    """Full URL to PUT an initialized artifact's bytes to.

    A presigned (S3) link is used exactly as given. In local-storage mode the API sends a path that already
    starts with ``/api/v1`` (``/api/v1/repos/.../upload-local``); prefixing ``/api/v1`` again made every such
    upload a 404. A path that already has the prefix is used as it is, one without it gets it added.
    """
    if is_presigned:
        return upload_url
    path = upload_url if upload_url.startswith("/") else f"/{upload_url}"
    if path == "/api/v1" or path.startswith("/api/v1/"):
        return f"{API_URL}{path}"
    return f"{API_URL}/api/v1{path}"


def _put_file(upload_url: str, is_presigned: bool, data: bytes, content_type: str) -> Optional[str]:
    """PUT raw bytes for an initialized artifact. Returns None on success, else an error string.

    Presigned (S3) uploads go straight to the bucket with no auth; the local-driver fallback
    PUTs back to our API and must carry the agent's credential.
    """
    headers = {"Content-Type": content_type or "application/octet-stream"}
    url = _upload_target(upload_url, is_presigned)
    if not is_presigned:
        headers.update(_auth_header())
    try:
        with httpx.Client(timeout=120.0) as client:
            resp = client.put(url, content=data, headers=headers)
        if resp.status_code >= 400:
            return f"upload PUT failed (HTTP {resp.status_code}): {resp.text[:200]}"
    except httpx.HTTPError as e:
        return f"upload PUT error: {e}"
    return None


def _text_to_doc(text: str) -> dict:
    """Minimal TipTap/ProseMirror content_json from plain text (one paragraph per line)."""
    lines = text.split("\n") if text else []
    content = [
        {"type": "paragraph", "content": ([{"type": "text", "text": ln}] if ln else [])}
        for ln in lines
    ]
    return {"type": "doc", "content": content or [{"type": "paragraph"}]}


def _text_to_html(text: str) -> str:
    import html as _html
    if not text:
        return "<p></p>"
    return "".join(f"<p>{_html.escape(ln)}</p>" for ln in text.split("\n"))


@mcp.tool()
def attach_artifact(
    filename: str,
    content_text: str = "",
    content_base64: str = "",
    content_type: str = "",
    kind: str = "",
    platform: str = "",
    make_public: bool = False,
    issue_number: int = 0,
    release_id: str = "",
    release: str = "",
    milestone_id: str = "",
    owner: str = "",
    repo: str = "",
) -> Any:
    """Attach a file artifact (build, log, report, archive, binary) to a milestone, an issue, OR a release.

    Provide the bytes as content_text (UTF-8 text/logs) OR content_base64 (binary, e.g. an APK).
    Target a milestone via ``milestone_id`` (the release/delivery unit — prefer this for build
    outputs), the release by NAME via ``release`` (resolved against this repo) or by UUID via
    ``release_id``, or an issue via ``issue_number``. Pass exactly one target. kind
    (apk/aab/binary/archive/other) and platform (android/ios) are auto-derived from the filename
    extension when omitted. make_public=True also mints a public /d/<token> download link. Best
    for small/medium files — base64 travels inside the MCP message, so very large builds should
    use a direct presigned upload instead. Returns the finalized artifact (id, name, download_url, ...).
    """
    o, r = _repo(owner, repo)
    # Resolve a release NAME to its id (so callers don't need the UUID).
    if release and not release_id:
        rel_resp = _request("GET", f"/repos/{o}/{r}/releases")
        release_id = next(iter(_match_ids(
            (rel_resp or {}).get("releases") if isinstance(rel_resp, dict) else rel_resp,
            [release], ("name",))), None) or ""
        if not release_id:
            return {"error": True, "detail": f"Release '{release}' not found in {o}/{r}"}
    if not issue_number and not release_id and not milestone_id:
        raise ValueError("pass one of: milestone_id, issue_number, release (name), or release_id")
    if content_base64:
        try:
            data = base64.b64decode(content_base64)
        except Exception as e:  # noqa: BLE001
            return {"error": True, "detail": f"invalid content_base64: {e}"}
    else:
        data = content_text.encode("utf-8")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not kind:
        kind, derived_platform = _KIND_BY_EXT.get(ext, ("other", ""))
        platform = platform or derived_platform

    init_path = (
        f"/repos/{o}/{r}/releases/{release_id}/assets" if release_id
        else f"/repos/{o}/{r}/issues/milestones/{milestone_id}/assets" if milestone_id
        else f"/repos/{o}/{r}/issues/{issue_number}/assets"
    )
    init = _request("POST", init_path, json={
        "name": filename,
        "content_type": content_type or "application/octet-stream",
        "size_bytes": len(data),
        "kind": kind,
        "platform": platform or None,
        "label": filename,
    })
    if isinstance(init, dict) and init.get("error"):
        return init

    err = _put_file(init["upload_url"], init["is_presigned"], data, content_type or "application/octet-stream")
    if err:
        return {"error": True, "detail": err}

    artifact_id = init["artifact_id"]
    result = _request("POST", f"/repos/{o}/{r}/assets/{artifact_id}/complete", json={})
    if make_public and not (isinstance(result, dict) and result.get("error")):
        result = _request("POST", f"/repos/{o}/{r}/assets/{artifact_id}/share", json={"is_public": True})
    return result


@mcp.tool()
def create_document(
    title: str,
    content: str = "",
    scope: str = "repo",
    context_type: str = "",
    category: str = "",
    is_template: bool = False,
    folder_id: str = "",
    owner: str = "",
    repo: str = "",
) -> Any:
    """Create/upload a knowledge or spec document (design note, decision record, report, etc.).

    content is plain text/markdown (stored as the document body). scope="repo" (default) or
    "workspace" to share it across the workspace.

    `category` is the human-facing classification (slug or name, e.g. 'architecture' /
    'Product Spec' / 'Design Doc' — call list_document_categories for the valid set); it is
    distinct from `context_type` (the internal retrieval taxonomy: durable_knowledge |
    decision | working_state | transcript), and the category supplies a sensible default
    context_type if you omit one. Set `is_template=True` when uploading a reusable
    template/skeleton rather than real content. `folder_id` files the doc into a folder (from
    list_folders/create_folder); omit for the repo root. Returns the created document.
    """
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents", json={
        "title": title,
        "content_json": _text_to_doc(content),
        "content_html": _text_to_html(content),
        "content_text": content,
        # Omitted (empty) → server inherits the category's default context_type.
        "context_type": context_type or None,
        "scope": scope,
        "category": category or None,
        "is_template": is_template,
        "folder_id": folder_id or None,
    })


@mcp.tool()
def request_document_review(doc_id: str, reviewer_usernames: str,
                            owner: str = "", repo: str = "") -> Any:
    """Route a document into specific people's review queues (the handoff step). ``reviewer_usernames``
    is a comma-separated list of workspace usernames — each gets a pending review of this document (it
    appears in their Reviews queue). Use this to hand a document to the right reviewer(s). Requires write
    access to the doc; the review decision itself stays human. Returns {status, reviewers}."""
    o, r = _repo(owner, repo)
    names = [u.strip().lstrip("@") for u in (reviewer_usernames or "").split(",") if u.strip()]
    if not names:
        raise ValueError("reviewer_usernames is required — comma-separated workspace usernames")
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/request-review",
                    json={"reviewer_usernames": names})


@mcp.tool()
def list_review_queue(status: str = "pending") -> Any:
    """List the documents in the CALLING identity's review queue — every document routed to them for
    review, across all repos. ``status`` filters by pending | approved | changes_requested (default
    pending). Returns each review's document (id, title), owning owner/repo, who requested it, when, the
    reviewed revision, and open-comment count. (Scoped to whoever the API key/agent authenticates as.)"""
    params = {"status": status} if status else None
    return _request("GET", "/reviews", params=params)


@mcp.tool()
def list_document_reviewers(doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Show who a document is currently routed to for review + each reviewer's decision (pending /
    approved / changes_requested), plus the document's rolled-up review_status. Use to see the state of a
    handoff before re-routing."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/reviews")


@mcp.tool()
def submit_document_review(doc_id: str, decision: str, body: str = "",
                           owner: str = "", repo: str = "") -> Any:
    """Record the calling reviewer's decision on a document routed to them. ``decision`` is 'approved' or
    'changes_requested'; ``body`` is an optional note. Only a routed (pending) reviewer may act, on their
    own review. When all reviewers approve, the document's review_status rolls up to approved.
    HUMAN-ONLY (accountability): an agent key gets 403 — agents may route (request_document_review) and
    read (list_document_reviewers / list_review_queue) reviews, never decide them."""
    o, r = _repo(owner, repo)
    if decision not in ("approved", "changes_requested"):
        raise ValueError("decision must be 'approved' or 'changes_requested'")
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/reviews",
                    json={"status": decision, "body": body or None})


# ── document comment threads ──────────────────────────────────────────────────
# Open threads on a document's current version block its approval, so an agent that writes or
# revises a doc reads what reviewers said, answers in the thread, and resolves what it has dealt
# with. Each tool works on a repo document (owner/repo) or a workspace document (``workspace`` slug).


@mcp.tool()
def list_document_comments(doc_id: str, open_only: bool = True, workspace: str = "",
                           owner: str = "", repo: str = "") -> Any:
    """Comments on a document. By default only the threads still OPEN on the current version (exactly
    the ones that block approval) with their replies; ``open_only=False`` returns every comment.

    Each comment has ``id``, ``body``, ``author_username``, ``resolved``, ``parent_comment_id`` (null on
    a thread's first comment, else the thread it replies to), ``revision_number``, and where it points:
    ``section_ref`` and/or ``line_start``/``line_end`` with ``anchor_text`` (the commented text),
    ``attachments`` (files/links on the comment: ``filename``, ``content_type``, ``size``, ``url``) and,
    on workspace documents, ``edited_at`` (set when the author rewrote it). Pass ``workspace`` (its slug) for a workspace document; otherwise the repo (owner/repo) is used."""
    params = {"open_only": "true"} if open_only else None
    if workspace:
        return _request("GET", f"/workspaces/{workspace}/documents/{doc_id}/comments", params=params)
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/comments", params=params)


@mcp.tool()
def add_document_comment(doc_id: str, body: str, parent_comment_id: str = "", section_ref: str = "",
                         workspace: str = "", owner: str = "", repo: str = "") -> Any:
    """Comment on a document, or reply in a thread. To answer a reviewer, pass the thread's first
    comment id as ``parent_comment_id`` (from list_document_comments) and say what you changed or why
    you didn't. Without it this starts a new thread — optionally tied to a section via ``section_ref``.
    @mentions in ``body`` notify those people. Pass ``workspace`` (its slug) for a workspace document.
    Replying does not resolve the thread — call resolve_document_comment once it's dealt with."""
    if not body.strip():
        raise ValueError("body is required")
    payload = {"body": body, "parent_comment_id": parent_comment_id or None,
               "section_ref": section_ref or None}
    if workspace:
        return _request("POST", f"/workspaces/{workspace}/documents/{doc_id}/comments", json=payload)
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/comments", json=payload)


@mcp.tool()
def resolve_document_comment(doc_id: str, comment_id: str, resolved: bool = True, workspace: str = "",
                             owner: str = "", repo: str = "") -> Any:
    """Mark a comment thread resolved (or reopen it with ``resolved=False``). Safe to repeat — it sets
    the state rather than flipping it. Resolve only a thread you've actually dealt with (changed the
    doc, or replied explaining why not): the person approving can still see and reopen it.
    ``comment_id`` is the thread's first comment. Pass ``workspace`` (its slug) for a workspace document."""
    params = {"resolved": "true" if resolved else "false"}
    if workspace:
        return _request("PATCH", f"/workspaces/{workspace}/documents/{doc_id}/comments/{comment_id}/resolve",
                        params=params)
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/documents/{doc_id}/comments/{comment_id}/resolve",
                    params=params)


def _review_batches(comments: list) -> dict:
    """Group a document's comments into submitted review batches: ``{batch_id: [root threads]}``.
    A thread belongs to the batch of its ROOT comment; replies (an agent's answers included) travel
    with it whatever their own batch."""
    by_id = {c.get("id"): c for c in comments}

    def root_of(c):
        seen = set()
        while c.get("parent_comment_id") and c["parent_comment_id"] in by_id and c["id"] not in seen:
            seen.add(c["id"])
            c = by_id[c["parent_comment_id"]]
        return c

    replies: dict = {}
    for c in comments:
        if c.get("parent_comment_id"):
            replies.setdefault(root_of(c)["id"], []).append(c)
    batches: dict = {}
    for c in comments:
        if c.get("parent_comment_id") or not c.get("batch_id") or c.get("pending"):
            continue
        batches.setdefault(c["batch_id"], []).append({**c, "replies": replies.get(c["id"], [])})
    return batches


@mcp.tool()
def get_document_review(doc_id: str, batch_id: str = "", workspace: str = "",
                        owner: str = "", repo: str = "") -> Any:
    """The feedback a reviewer SUBMITTED AS ONE BATCH on a document (they annotated many passages with
    "Add to review", then "Submit review"). Returns the latest batch by default, or ``batch_id``'s.

    Apply the whole batch in ONE revision: read the document (get_document), make every change, save
    it with update_document (``draft=True`` for a larger rewrite, so a human sees the diff before it
    lands), then for EACH thread reply with add_document_comment(parent_comment_id=<thread id>) saying
    what you changed (or why not) and resolve_document_comment it.

    Returns ``{batch_id, reviewer, submitted_at, open, threads, other_batches}``. Each thread is the
    reviewer's comment (``body``; where it points: ``anchor_text`` = the quoted passage, ``section_ref``,
    ``line_start``/``line_end``; ``resolved``) with its ``replies``. A thread with no anchor is the
    review's overall note. ``open`` counts the unresolved threads. ``other_batches`` lists earlier
    batches (id, reviewer, size, when). ``batch_id`` is null when nothing has been submitted yet.
    Pass ``workspace`` (its slug) for a workspace document; otherwise the repo (owner/repo) is used."""
    comments = _document_comments(doc_id, workspace, owner, repo)
    if isinstance(comments, dict) and comments.get("error"):
        return comments
    return _review_payload(_review_batches(comments), batch_id)


def _document_comments(doc_id: str, workspace: str, owner: str, repo: str) -> Any:
    if workspace:
        res = _request("GET", f"/workspaces/{workspace}/documents/{doc_id}/comments")
    else:
        o, r = _repo(owner, repo)
        res = _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/comments")
    return res if isinstance(res, (list, dict)) else []


def _batch_submitted_at(threads: list) -> str:
    """When the batch was submitted. ``submitted_at`` is stamped on submit; batches from before it
    existed fall back to the latest comment's ``created_at`` (when it was drafted)."""
    return max((t.get("submitted_at") or t.get("created_at") or "") for t in threads)


def _review_payload(batches: dict, batch_id: str = "") -> dict:
    ordered = sorted(batches.items(), key=lambda kv: _batch_submitted_at(kv[1]), reverse=True)
    if batch_id:
        if batch_id not in batches:
            raise ValueError(f"No submitted review batch {batch_id} on this document")
        chosen = batch_id
    elif ordered:
        chosen = ordered[0][0]
    else:
        return {"batch_id": None, "reviewer": None, "submitted_at": None, "open": 0, "threads": [],
                "other_batches": [], "note": "No review has been submitted on this document yet."}
    threads = batches[chosen]
    return {
        "batch_id": chosen,
        "reviewer": threads[0].get("author_username"),
        "submitted_at": _batch_submitted_at(threads),
        "open": sum(1 for t in threads if not t.get("resolved")),
        "threads": threads,
        "other_batches": [
            {"batch_id": b, "reviewer": ts[0].get("author_username"), "threads": len(ts),
             "submitted_at": _batch_submitted_at(ts)}
            for b, ts in ordered if b != chosen
        ],
    }


WAIT_POLL_SECONDS = 5.0
# Under the ~5-minute idle limit MCP clients put on a remote tool call (Claude Code's default): a longer
# wait is cut off by the client and looks like a failure. The caller loops instead (see the docstring).
WAIT_MAX_SECONDS = 270


@mcp.tool()
async def wait_for_document_review(doc_id: str, after_batch_id: str = "", timeout_seconds: int = 240,
                                   workspace: str = "", owner: str = "", repo: str = "") -> Any:
    """WAIT until a reviewer submits a NEW review on a document, then return it (same shape as
    get_document_review). Use it right after you publish or revise a spec and ask a human to review
    it: the human annotates in the browser and presses "Submit review"; this call returns as soon as
    that batch lands, so you can apply it without the human coming back to tell you.

    "New" means submitted after the newest batch that existed when you started waiting — or after
    ``after_batch_id`` if you pass it (pass the ``batch_id`` of the last review you applied, so a
    review submitted between two calls is never missed).

    Returns the review as soon as one arrives. If ``timeout_seconds`` (max 270, kept under the
    client's tool-call time limit) pass with nothing new,
    returns ``{"batch_id": null, "waiting": true, "after_batch_id": ...}``: call again with that
    ``after_batch_id`` to keep waiting, or tell the human you'll pick it up later."""
    import asyncio
    import time

    def batches_now():
        res = _document_comments(doc_id, workspace, owner, repo)
        if isinstance(res, dict) and res.get("error"):
            return res
        return _review_batches(res)

    first = await asyncio.to_thread(batches_now)
    if isinstance(first, dict) and first.get("error") is True:
        return first
    if after_batch_id and after_batch_id not in first:
        raise ValueError(f"No submitted review batch {after_batch_id} on this document")
    if after_batch_id:
        baseline = _batch_submitted_at(first[after_batch_id])
        seen = {b for b, ts in first.items() if _batch_submitted_at(ts) <= baseline}
    else:
        seen = set(first)
        latest = _review_payload(first)
        after_batch_id = latest["batch_id"] or ""
    current = first
    deadline = time.monotonic() + max(1, min(int(timeout_seconds or 0), WAIT_MAX_SECONDS))
    while True:
        new = {b: ts for b, ts in current.items() if b not in seen} if isinstance(current, dict) else {}
        if new:
            newest = max(new.items(), key=lambda kv: _batch_submitted_at(kv[1]))[0]
            return _review_payload(current, newest)
        if time.monotonic() >= deadline:
            return {"batch_id": None, "waiting": True, "after_batch_id": after_batch_id or None,
                    "note": "No new review yet. Call wait_for_document_review again with this "
                            "after_batch_id to keep waiting."}
        await asyncio.sleep(WAIT_POLL_SECONDS)
        polled = await asyncio.to_thread(batches_now)
        if not (isinstance(polled, dict) and polled.get("error") is True):
            current = polled


@mcp.tool()
def update_document(doc_id: str, content: str, summary: str = "", draft: bool = False,
                    owner: str = "", repo: str = "") -> Any:
    """Replace a spec/document's BODY with new content (creates a new revision).

    `content` is the FULL new body as plain text/markdown — it REPLACES the whole body, so pass
    the complete text, not a diff (read the current body first with get_document, edit it, send it
    back whole). `summary` optionally notes what changed. Returns the created revision.

    Agent access is gated the same way as create_spec_section / create_acceptance_criterion: an
    agent may revise only while the spec is unapproved (readiness draft/needs_rework) and unlocked
    — a human owns approval (403 if approved, 409 if locked). Saving the revision re-triggers
    acceptance-criteria / test-spec extraction and scoring for human review, so edit the body and
    the derived ACs/tests re-draft automatically. To change AC status use update_acceptance_criterion;
    to add/remove ACs use create_/delete_acceptance_criterion.

    `draft=True` stages the edit in the document's working DRAFT instead of going live (the live
    version, knowledge base and readiness are untouched): call it repeatedly to build up the draft,
    then publish_document_draft to make it live, or discard_document_draft to drop it. Prefer drafts
    for larger rewrites so a human can see the change before it lands.

    Markdown is stored verbatim, so fenced visual blocks render in the document: ```mermaid
    (diagram), ```datamodel (Prisma schema → ER diagram), ```mockup (HTML screen), ```excalidraw
    (one-line JSON {"elements": [...]})."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/documents/{doc_id}/revision", json={
        "content_text": content,
        "content_json": _text_to_doc(content),
        "content_html": _text_to_html(content),
        "summary": summary or None,
        "draft": draft,
    })


@mcp.tool()
def publish_document_draft(doc_id: str, summary: str = "", owner: str = "", repo: str = "") -> Any:
    """Publish a document's working draft (built with update_document(draft=True)): it becomes the
    live version and the knowledge base, acceptance-criteria extraction and readiness catch up.
    `summary` records WHY (shown in version history). 400 if there's no draft. Agents may publish
    only while the spec is unapproved (draft / needs_rework) and unlocked."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/publish",
                    json={"summary": summary or None})


@mcp.tool()
def discard_document_draft(doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Drop a document's working draft, leaving the live version untouched (idempotent)."""
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/documents/{doc_id}/draft")


@mcp.tool()
def submit_spec_for_review(doc_id: str, reviewer_id: str = "", owner: str = "", repo: str = "") -> Any:
    """Move a spec from draft to IN REVIEW (agent-allowed: submitting executes work). Gate: every
    section needs at least one acceptance criterion — a body-only spec is auto-structured first.
    Optionally request a specific reviewer (user id). Approving or requesting changes stays human."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/submit-for-review",
                    json={"reviewer_id": reviewer_id or None})


@mcp.tool()
def resume_spec_editing(doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Reopen a spec that a reviewer bounced (needs_rework → draft) so it can be revised again."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/resume-editing")


@mcp.tool()
def update_spec_section(doc_id: str, section_id: str, title: str = "", content: str = "",
                        position: Optional[int] = None, owner: str = "", repo: str = "") -> Any:
    """Rename, rewrite or reorder a spec section (only the fields you pass change). Agents may
    restructure only while the spec is unapproved (draft / needs_rework) and unlocked. For a
    section's progress status use update_section_status."""
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/documents/{doc_id}/sections/{section_id}",
                    json={"title": title or None, "content": content or None, "position": position})


@mcp.tool()
def delete_spec_section(doc_id: str, section_id: str, owner: str = "", repo: str = "") -> Any:
    """Delete a spec section (and its acceptance criteria). Same agent gate as update_spec_section."""
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/documents/{doc_id}/sections/{section_id}")


@mcp.tool()
def update_acceptance_criterion_text(doc_id: str, section_id: str, ac_id: str, description: str = "",
                                     category: str = "", verification_method: str = "",
                                     position: Optional[int] = None, owner: str = "", repo: str = "") -> Any:
    """Edit an acceptance criterion's wording, category, verification method or position. Same agent
    gate as other structure edits. To record progress (met + evidence) use update_acceptance_criterion;
    waiving stays human-only."""
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/documents/{doc_id}/sections/{section_id}/acceptance-criteria/{ac_id}",
                    json={"description": description or None, "category": category or None,
                          "verification_method": verification_method or None, "position": position})


@mcp.tool()
def get_document_template(category: str = "", owner: str = "", repo: str = "") -> Any:
    """Templates for new documents. With `category` (a document type slug/name, e.g.
    'product-spec', 'architecture'; list_document_categories shows them all), the first entry is
    that type's skeleton — the sections a document of that type must have. Use it before create_document(category=...) so the body follows the expected structure."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/templates", params={"category": category} if category else None)


@mcp.tool()
def list_issue_comments(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Read an issue's comment thread (oldest first) — what humans and other agents have said."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/comments")


@mcp.tool()
def check_issue_transition(issue_number: int, to_state: str, owner: str = "", repo: str = "") -> Any:
    """Preview whether an issue can move to `to_state` (e.g. 'closed') WITHOUT changing it. Returns
    {allowed, blockers[]} — each blocker names the unmet gate (e.g. acceptance criteria not met), so
    you can fix it before attempting the change."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/check-transition", json={"to_state": to_state})


@mcp.tool()
def get_issue_lifecycle(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """An issue's lifecycle: which stage it's in and what's done / outstanding to move on."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/lifecycle")


@mcp.tool()
def set_version_label(doc_id: str, label: str, revision_number: int, workspace: str = "",
                      owner: str = "", repo: str = "") -> Any:
    """Put a version label (e.g. 'dev', 'qa', 'production' — the workspace defines the set) on a
    published version of a document. A label sits on ONE version per document, so this MOVES it off
    whichever version had it. Protected labels (production by default) can only be moved by a human.
    Pass ``workspace`` (its slug) for a workspace document; otherwise the repo (owner/repo) is used."""
    payload = {"revision_number": revision_number}
    if workspace:
        return _request("PUT", f"/workspaces/{workspace}/documents/{doc_id}/labels/{label}", json=payload)
    o, r = _repo(owner, repo)
    return _request("PUT", f"/repos/{o}/{r}/documents/{doc_id}/labels/{label}", json=payload)


@mcp.tool()
def remove_version_label(doc_id: str, label: str, workspace: str = "", owner: str = "", repo: str = "") -> Any:
    """Take a version label off a document (no version carries it afterwards). Protected labels
    (production by default) can only be removed by a human. Pass ``workspace`` (its slug) for a
    workspace document; otherwise the repo (owner/repo) is used."""
    if workspace:
        return _request("DELETE", f"/workspaces/{workspace}/documents/{doc_id}/labels/{label}")
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/documents/{doc_id}/labels/{label}")


@mcp.tool()
def get_document_at_label(doc_id: str, label: str, workspace: str = "", owner: str = "", repo: str = "") -> Any:
    """Read the version of a document a label points to — e.g. label='production' for the spec as
    released, rather than the latest draft. Returns that revision's number and content. Pass
    ``workspace`` (its slug) for a workspace document; otherwise the repo (owner/repo) is used."""
    if workspace:
        return _request("GET", f"/workspaces/{workspace}/documents/{doc_id}/at/{label}")
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/at/{label}")


@mcp.tool()
def set_document_stage(doc_id: str, stage_key: str, workspace: str = "", owner: str = "",
                       repo: str = "") -> Any:
    """Move a document to a workspace-defined stage (e.g. 'In Review' → 'Legal Review'). Within the
    document's current phase the move is free. A stage in another phase also changes the phase, with
    the same rules as the matching action: an agent may submit a draft for review (draft → in review),
    but approving, requesting changes, starting, finishing, reworking and reopening are human-only —
    the error says so. Pass ``workspace`` (its slug) for a workspace document; otherwise the repo
    (owner/repo) is used."""
    payload = {"stage_key": stage_key}
    if workspace:
        return _request("PUT", f"/workspaces/{workspace}/documents/{doc_id}/stage", json=payload)
    o, r = _repo(owner, repo)
    return _request("PUT", f"/repos/{o}/{r}/documents/{doc_id}/stage", json=payload)


@mcp.tool()
def list_repo_members(owner: str = "", repo: str = "") -> Any:
    """People who can be assigned issues in this repo ([{id, username}]). Use usernames with
    update_issue(assignees=[...]) / create_task(assignees=[...])."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/members")


@mcp.tool()
def list_folders(owner: str = "", repo: str = "") -> Any:
    """List the repo's document folders (id, name, parent_id, path). Use to see the folder
    structure before filing a spec with create_document(folder_id=...) or moving one with
    move_document."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/folders")


@mcp.tool()
def create_folder(name: str, parent_folder_id: str = "", owner: str = "", repo: str = "") -> Any:
    """Create a document folder to organize specs/docs. parent_folder_id nests it under
    another folder (omit for a top-level folder). Returns the created folder."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/folders",
                    json={"name": name, "parent_id": parent_folder_id or None})


@mcp.tool()
def move_document(doc_id: str, folder_id: str, owner: str = "", repo: str = "") -> Any:
    """Move a document into a folder (folder_id from list_folders/create_folder). Use to
    organize existing specs. (Moving back to the repo root isn't supported here — do that in
    the web UI; an empty folder_id is a no-op.)"""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/documents/{doc_id}/folder",
                    json={"folder_id": folder_id or None})


@mcp.tool()
def add_document_reference(doc_id: str, referenced_doc_id: str,
                           owner: str = "", repo: str = "") -> Any:
    """Link one document to another (an outgoing reference edge), idempotent. Use to connect
    related specs — e.g. point an umbrella/index spec at each of its children, or a spec at a
    reference doc it depends on. Both docs must live in the same repo; a doc can't reference
    itself. Organizational action (agent-allowed)."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/references/{referenced_doc_id}")


@mcp.tool()
def remove_document_reference(doc_id: str, referenced_doc_id: str,
                              owner: str = "", repo: str = "") -> Any:
    """Remove an outgoing reference edge from one document to another (idempotent)."""
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/documents/{doc_id}/references/{referenced_doc_id}")


@mcp.tool()
def list_document_references(doc_id: str, owner: str = "", repo: str = "") -> Any:
    """List the documents this document references (outgoing edges) — each a {id, title, ...}."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/documents/{doc_id}/references")


@mcp.tool()
def link_document_to_issue(issue_number: int, doc_id: str, primary: bool = False,
                           revision_number: Optional[int] = None,
                           owner: str = "", repo: str = "") -> Any:
    """Link a spec/document to an EXISTING issue (idempotent). This is how you SET or RE-POINT an
    issue's spec after it was created — `create_task`'s `spec_id` only applies at creation, so use
    this to bind a spec authored later, or to move an issue onto a revised/superseding spec.

    Two kinds of link (atlas #355): pass `primary=True` to make it the issue's PRIMARY spec — the
    ONE document whose acceptance criteria drive the close-gate (setting a new primary clears the
    old one and stamps the current revision for staleness). Omit it (default) for a SECONDARY
    reference, which is linked for context but does not gate. Organizational/execution action
    (agent-allowed); a human still approves the spec and closes the work.

    Links are VERSION-SPECIFIC: a new link pins the document's current version. Pass
    `revision_number` to pin a specific published version, or to RE-PIN an existing link (e.g. move
    the issue onto the latest version after the spec changed). Returns the linked document with
    is_primary, spec_is_stale, linked_revision_number, current_revision_number and link_is_stale
    (a newer version exists than the one this issue refers to)."""
    o, r = _repo(owner, repo)
    params = {}
    if primary:
        params["primary"] = "true"
    if revision_number is not None:
        params["revision_number"] = revision_number
    return _request("POST", f"/repos/{o}/{r}/issues/{issue_number}/documents/{doc_id}",
                    params=params or None)


@mcp.tool()
def set_primary_spec(issue_number: int, doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Designate a document as the issue's PRIMARY spec (atlas #355) — the one whose acceptance
    criteria drive the close-gate. Links it if needed, clears any other primary, and stamps the
    current revision as the staleness anchor. Returns the re-evaluated AC snapshot
    (acceptance_total / met / not_met) plus spec_is_stale, readiness, and is_locked, so you can see
    the gate impact immediately. Agent-allowed; a human still approves the spec and closes."""
    o, r = _repo(owner, repo)
    return _request("PUT", f"/repos/{o}/{r}/issues/{issue_number}/documents/{doc_id}/primary")


@mcp.tool()
def unlink_document_from_issue(issue_number: int, doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Unlink a spec/document from an issue (idempotent). Removes the issue↔spec link so the issue
    no longer gates on that document's acceptance criteria. Removing the primary leaves the issue
    with no primary spec (the gate then falls back to any remaining linked docs)."""
    o, r = _repo(owner, repo)
    return _request("DELETE", f"/repos/{o}/{r}/issues/{issue_number}/documents/{doc_id}")


@mcp.tool()
def list_issue_documents(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """List the documents/specs linked to an issue — each a {id, title, is_primary, spec_is_stale,
    ...}, primary first. `is_primary` marks the spec that drives the close-gate; `spec_is_stale` is
    true when that primary has been revised since it was made primary (atlas #355)."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/issues/{issue_number}/documents")


@mcp.tool()
def extract_spec_sections_from_body(doc_id: str, owner: str = "", repo: str = "") -> Any:
    """Derive spec sections + draft acceptance criteria from a document's markdown body,
    deterministically (no LLM key needed). Call right after create_document so a spec has
    the structured sections/ACs the review gate requires — headings become sections and
    `AC:`-prefixed lines become draft criteria. Structure-editing only; refused if the spec
    is locked. Idempotent. Returns the counts created."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/documents/{doc_id}/extract-from-body")


@mcp.tool()
def create_note(body: str, title: str = "", tags: str = "", share: bool = False,
                issue_number: int = 0, doc_id: str = "", pr_url: str = "",
                owner: str = "", repo: str = "") -> Any:
    """Save a personal note — e.g. a summary of the discussion you just had — to the repo.

    A note is a lightweight, PERSONAL scratchpad (private to you by default), distinct from a
    governed document and never fed to agent context. `body` is markdown you supply (the
    summary). `tags` is a comma-separated list. Set `share=True` to make it visible to the
    workspace (read-only for others). Optionally link an `issue_number` / `doc_id` / `pr_url`.
    Returns the created note."""
    o, r = _repo(owner, repo)
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    return _request("POST", f"/repos/{o}/{r}/notes", json={
        "title": title or None,
        "body": body,
        "tags": tag_list,
        "is_shared": share,
        "source": "claude-code",
        "issue_number": issue_number or None,
        "doc_id": doc_id or None,
        "pr_url": pr_url or None,
    })


@mcp.tool()
def list_notes(q: str = "", tag: str = "", issue_number: int = 0,
               owner: str = "", repo: str = "") -> Any:
    """List your notes (plus workspace-shared ones) in the repo, newest-first. Filter by
    free-text `q` (title/body), a `tag`, or a linked `issue_number`. Read one with get_note."""
    o, r = _repo(owner, repo)
    params: dict = {}
    if q:
        params["q"] = q
    if tag:
        params["tag"] = tag
    if issue_number:
        params["issue_number"] = issue_number
    return _request("GET", f"/repos/{o}/{r}/notes", params=params)


@mcp.tool()
def get_note(note_id: str, owner: str = "", repo: str = "") -> Any:
    """Read one note by id (must be yours or shared to the workspace)."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/notes/{note_id}")


@mcp.tool()
def promote_note(note_id: str, target: str = "document", owner: str = "", repo: str = "") -> Any:
    """Promote one of your notes from a dead-end scratchpad into durable, retrievable knowledge
    or tracked work.

    `target="document"` (default) drafts a governed research-note Document from the note — this
    ENTERS agent context (assemble_context), unlike the note itself — and links it back
    (note.doc_id). `target="issue"` files a task from the note (note.issue_number). Idempotent:
    re-promoting to a target the note already has returns the existing one. Approving/verifying
    the resulting document stays human-only. Returns {target, already_promoted, note, ...}."""
    if target not in ("document", "issue"):
        raise ValueError("target must be 'document' or 'issue'")
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/notes/{note_id}/promote", params={"target": target})


# ── tools: agent-driven document approvals (atlas #680) ─────────────────────────
# The "approvals agent" drives approval workflows: poll awaiting-agent runs, read a run's document +
# current stage criteria, then advance / ask / answer / reject. Atlas enforces the human-only final
# approval — these tools cannot approve. ``workspace`` is the workspace slug.


@mcp.tool()
def list_approval_runs(workspace: str, status: str = "awaiting_agent", document_id: str = "") -> Any:
    """Find approval runs to act on. Poll with the default status='awaiting_agent' to get runs parked
    for you to decide. Returns each run's id, document, status, current stage (name + CRITERIA to judge
    against), history, and open questions. Pass status='' for all statuses, or a document_id to filter."""
    params: dict = {}
    if status:
        params["status"] = status
    if document_id:
        params["document_id"] = document_id
    return _request("GET", f"/workspaces/{workspace}/approvals/runs", params=params)


@mcp.tool()
def get_approval_run(workspace: str, run_id: str) -> Any:
    """Full context for one run: the document (title + content), the current stage and its CRITERIA,
    the prior stage decisions, and any open questions with answers. Read this, then decide."""
    return _request("GET", f"/workspaces/{workspace}/approvals/runs/{run_id}")


@mcp.tool()
def advance_approval_run(workspace: str, run_id: str, rationale: str, from_position: int = -1) -> Any:
    """Advance the run past its current stage — you judged the stage's criteria MET. ``rationale`` is
    REQUIRED (the audit record of why). Pass ``from_position`` = the run's current_position you're
    acting on (optimistic concurrency; omit/-1 to skip the check). On the FINAL stage this parks the
    run at 'awaiting_final_approval' — it does NOT approve; a human must."""
    body: dict = {"rationale": rationale}
    if from_position is not None and from_position >= 0:
        body["from_position"] = from_position
    return _request("POST", f"/workspaces/{workspace}/approvals/runs/{run_id}/advance", json=body)


@mcp.tool()
def ask_approval_question(workspace: str, run_id: str, question: str, from_position: int = -1) -> Any:
    """Post a question for a human to decide when the current stage can't be judged autonomously. The
    run BLOCKS. Atlas records the question + notifies the stage's responsible person in-app; YOU deliver
    it to Slack and later report the answer via answer_approval_question."""
    body: dict = {"question": question}
    if from_position is not None and from_position >= 0:
        body["from_position"] = from_position
    return _request("POST", f"/workspaces/{workspace}/approvals/runs/{run_id}/ask", json=body)


@mcp.tool()
def answer_approval_question(workspace: str, run_id: str, question_id: str, answer: str,
                            answered_by_label: str = "", answered_by_source: str = "",
                            answered_by_id: str = "") -> Any:
    """Report a human's answer to a blocked run's question (e.g. a Slack reply) + WHO said it, so Atlas
    records attribution. The run returns to 'awaiting_agent' for you to re-decide. ``answered_by_label``
    = display name (e.g. 'Jane – Legal'); ``answered_by_source`` (e.g. 'slack') + ``answered_by_id``
    (e.g. the Slack user id) pin the identity."""
    ext: dict = {}
    if answered_by_source:
        ext["source"] = answered_by_source
    if answered_by_id:
        ext["id"] = answered_by_id
    if answered_by_label:
        ext["label"] = answered_by_label
    return _request("POST", f"/workspaces/{workspace}/approvals/runs/{run_id}/answer",
                    json={"question_id": question_id, "answer": answer,
                          "answered_by_label": answered_by_label or None,
                          "answered_by_external": ext or None})


@mcp.tool()
def reject_approval_run(workspace: str, run_id: str, reason: str) -> Any:
    """Send the document back to its author — it can't be approved as-is. Sets the document to
    'needs_rework' and ends the run. ``reason`` is required (recorded + shown to the author)."""
    return _request("POST", f"/workspaces/{workspace}/approvals/runs/{run_id}/reject",
                    json={"reason": reason})


class InboundGuard:
    """ASGI guard in front of the hosted ``/mcp`` endpoint (streamable-http).

    The MCP server itself does no authZ — it forwards each caller's credential to Atlas, which is the
    real gate. This closes the two gaps that leaves when the endpoint is public:
      * an unauthenticated **open relay** — reject any ``/mcp`` request that carries no forwardable
        credential (``X-API-Key`` or ``Authorization``) before it reaches the proxy, so anonymous
        callers can't drive the transport at all;
      * optional shared **gateway token** — when ``MCP_INBOUND_TOKEN`` is set, also require a matching
        ``X-MCP-Token`` header (a coarse "only our clients" gate on top of per-user keys);
      * **rate-limiting** — a fixed-window per-credential cap (``MCP_RATE_LIMIT_RPM``, default 300/min,
        0 disables) plus ``MCP_RATE_LIMIT_BURST`` extra requests per window (default 60) for agents that
        post progress frequently; a 429 carries ``Retry-After`` (seconds until the window resets).

    Presence-only (it does NOT validate the key — Atlas 401s a bad one); lifespan/websocket/non-``/mcp``
    scopes pass straight through. In-memory counters are per-process (best-effort behind >1 worker).
    """

    def __init__(self, app, *, mount: str = "/mcp", shared_token: Optional[str] = None,
                 rpm: int = 300, window: int = 60, burst: int = 0):
        self.app = app
        self.mount = mount
        self.shared_token = shared_token or None
        self.rpm = max(0, rpm)
        self.burst = max(0, burst)
        self.window = window
        self._hits: dict[str, tuple[float, int]] = {}

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        guarded = self.mount in ("", "/") or path == self.mount or path.startswith(self.mount.rstrip("/") + "/")
        if scope.get("type") != "http" or not guarded:
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        cred = headers.get("x-api-key") or headers.get("authorization")
        if not cred:
            return await self._deny(send, 401, "missing credential — send X-API-Key or Authorization")
        if self.shared_token and headers.get("x-mcp-token") != self.shared_token:
            return await self._deny(send, 401, "invalid or missing X-MCP-Token")
        if self.rpm and self._over_limit(cred):
            start, _ = self._hits.get(cred, (time.time(), 0))
            retry = max(1, int(self.window - (time.time() - start)) + 1)
            return await self._deny(send, 429, f"rate limit exceeded — retry in {retry}s",
                                    extra_headers=[(b"retry-after", str(retry).encode())])
        return await self.app(scope, receive, send)

    def _over_limit(self, key: str) -> bool:
        now = time.time()
        if len(self._hits) > 10000:  # opportunistic prune of stale windows
            self._hits = {k: v for k, v in self._hits.items() if now - v[0] < self.window}
        start, count = self._hits.get(key, (now, 0))
        if now - start >= self.window:
            self._hits[key] = (now, 1)
            return False
        count += 1
        self._hits[key] = (start, count)
        return count > self.rpm + self.burst

    async def _deny(self, send, code: int, msg: str, extra_headers: Optional[list] = None) -> None:
        body = json.dumps({"error": msg}).encode()
        await send({"type": "http.response.start", "status": code,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())] + (extra_headers or [])})
        await send({"type": "http.response.body", "body": body})


def _hosted_app(transport: str) -> "InboundGuard":
    """The ASGI app for a hosted transport, always behind :class:`InboundGuard`.

    Both hosted transports need the guard: DNS-rebinding protection is off for them (see
    _fastmcp_kwargs), so without it an SSE server would be an open relay — and one that also has
    GPM_API_KEY set would let anyone act with that key. streamable-http guards its ``/mcp`` endpoint;
    SSE guards every path (``/sse`` and ``/messages/`` both drive tools)."""
    if transport == "streamable-http":
        inner = mcp.streamable_http_app()
        mount = getattr(getattr(mcp, "settings", None), "streamable_http_path", "/mcp") or "/mcp"
    elif transport == "sse":
        inner, mount = mcp.sse_app(), "/"
    else:
        raise ValueError(f"not a hosted transport: {transport}")
    return InboundGuard(
        inner, mount=mount,
        shared_token=os.environ.get("MCP_INBOUND_TOKEN") or None,
        rpm=int(os.environ.get("MCP_RATE_LIMIT_RPM", "300")),
        burst=int(os.environ.get("MCP_RATE_LIMIT_BURST", "60")),
    )


def mount_on(app) -> Any:
    """Serve the MCP endpoint from an existing Starlette/FastAPI app at ``/mcp`` (streamable HTTP),
    behind the same :class:`InboundGuard` as the standalone server.

    Returns the SDK's session manager: the host app must run it for its lifetime
    (``async with mcp_server.mount_on(app).run(): ...`` in its lifespan), because a mounted app's
    own lifespan isn't run by the host."""
    inner = mcp.streamable_http_app()
    path = getattr(getattr(mcp, "settings", None), "streamable_http_path", "/mcp") or "/mcp"
    for route in inner.routes:
        app.router.routes.append(route)
    app.add_middleware(
        InboundGuard, mount=path,
        shared_token=os.environ.get("MCP_INBOUND_TOKEN") or None,
        rpm=int(os.environ.get("MCP_RATE_LIMIT_RPM", "300")),
        burst=int(os.environ.get("MCP_RATE_LIMIT_BURST", "60")),
    )
    return mcp.session_manager


def main() -> None:
    # Transport + hosted bind config were resolved at construction (see _fastmcp_kwargs).
    if _TRANSPORT in ("streamable-http", "sse"):
        import uvicorn
        uvicorn.run(_hosted_app(_TRANSPORT), host="0.0.0.0",
                    port=int(os.environ.get("PORT", "8000")), log_level="info")
    else:
        mcp.run(transport=_TRANSPORT)


if __name__ == "__main__":
    main()
