"""Agentic spec writer — atlas side (atlas #478/#479). GATED (SPEC_WRITER_SDK_ENABLED).

Per the design (docs/spec-writer-full-chat-agent-sdk-plan.md), the Claude Agent SDK runs INSIDE a
Freestyle VM, not on the worker. So this module's job is the *atlas side* of a spec-writer turn:

  1. EMIT the project memory (CLAUDE.md) from atlas's durable context → the injected system prompt.
  2. Assemble the MCP tool sources (atlas `ros` MCP + read-only tracker MCP) as remote-http configs.
  3. Lock the tool surface to READS.
  4. Delegate execution to freestyle-svc (freestyle_client.run_agent_turn) — the SDK + repo tools +
     emit_spec run in the VM (freestyle-svc/src/agent-driver.ts).

Design invariants: atlas is the source of truth for memory (emitted fresh, injected, `setting_sources=[]`
in-VM for isolation); READ-ONLY (allow-list + the driver's PreToolUse deny); per-tenant creds injected
per run. Nothing is created until a human acts on the returned spec.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.document import Document
from . import spec_questions, freestyle_client

# Per-turn budget (seconds): a misbehaving VM turn falls back to the single-shot writer after this,
# so keep it modest (a bad turn shouldn't hang a spec-gen/chat request for minutes). Env-tunable —
# raise SPEC_WRITER_SDK_TIMEOUT_S if legit grounded turns need longer (fallback stays safe). #479.
_TURN_TIMEOUT_S = float(getattr(settings, "SPEC_WRITER_SDK_TIMEOUT_S", 120))


def is_enabled() -> bool:
    """Off unless the flag is on AND freestyle-svc is reachable (that's where the SDK runs)."""
    return bool(getattr(settings, "SPEC_WRITER_SDK_ENABLED", False)) and freestyle_client.is_enabled()


# Fixed SDK EXECUTION tools (repo grounding + the in-VM proposal tools). These are runtime tools,
# not atlas capabilities, so they're always present regardless of the governed role.
_SDK_EXEC_TOOLS: list[str] = ["Read", "Grep", "Glob", "mcp__spec__emit_spec", "mcp__spec__propose_plan"]

# Self-routing guidance (atlas #495) appended to the system prompt when router=True: the agent
# decides edit / plan / answer itself, via which tool it calls. Governance holds — the tools are
# propose-only; a human applies. Never mutate anything directly.
_ROUTER_GUIDANCE = (
    "\n\n## How to respond\n"
    "Read the message and do the ONE thing it asks, then stop:\n"
    "- CHANGE the spec → call `emit_spec` with the FULL updated spec markdown.\n"
    "- PLAN the work → call `propose_plan` with the epic + user stories JSON.\n"
    "- ANSWER a question → reply in plain text and call NO proposal tool.\n"
    "The document editor renders GitHub-flavored markdown: use ```mermaid diagrams, tables and "
    "> [!TIP] callouts in the spec where they make it clearer.\n"
    "Ground yourself by reading the repo first. Do only what was asked; never mutate anything "
    "(you propose — a human applies)."
)

_READ_PREFIXES = ("get_", "list_", "search", "read", "assemble_", "find_", "fetch")
_MUTATING_HINTS = ("create", "update", "delete", "close", "add", "move", "set_", "write",
                   "edit", "promote", "attach", "link", "comment", "transition", "mark_")


# The ONLY shape agent frames take once they cross freestyle-svc → Atlas. The VM driver (Claude Agent
# SDK today; OpenCode tomorrow) may emit richer objects, but Atlas sees exactly these primitive keys.
_FRAME_KEYS = ("type", "text", "tool", "target", "role")


def _normalize_frames(frames) -> list:
    """Boundary guard (atlas #626): normalize the VM's turn frames to a fixed, primitive shape —
    ``{type, text, tool, target, role}`` — dropping anything else the driver emits (raw SDK message /
    tool_use objects, tool payloads, nested shapes). Keeping this the SINGLE normalization point at the
    freestyle-svc boundary is what makes a future agent-harness swap a driver-only change: no SDK-
    specific shape ever enters Atlas, so nothing above this line is coupled to Claude Code."""
    out = []
    for f in (frames or []):
        if not isinstance(f, dict):
            continue
        nf = {k: f[k] for k in _FRAME_KEYS
              if k in f and isinstance(f[k], (str, int, float, bool, type(None)))}
        if nf.get("type"):
            out.append(nf)
    return out


def summarize_tool_calls(frames: list) -> str:
    """One compact run-timeline line naming the agent's tool calls — the grounding proof (atlas #479).
    Names + count only (no tool payloads), so it's cheap on the DB and never touches the model context.
    Picks up a per-call ``target`` (file/pattern) when the driver provides one; degrades to names."""
    calls = [f for f in (frames or []) if isinstance(f, dict) and f.get("type") == "tool_call"]
    if not calls:
        return ""
    shown = []
    for c in calls[:15]:
        name = str(c.get("tool") or "?").split("__")[-1]
        tgt = str(c.get("target") or "").strip()
        shown.append((f"{name} {tgt}".strip())[:60])
    more = f" (+{len(calls) - 15} more)" if len(calls) > 15 else ""
    return f"🔧 grounded via {len(calls)} tool call(s): " + " · ".join(shown) + more


def _ros_is_read(name: str) -> bool:
    """Read-only ceiling on a ros capability name — the spec agent proposes, it never writes."""
    n = (name or "").lower()
    if any(h in n for h in _MUTATING_HINTS):
        return False
    return n.startswith(_READ_PREFIXES)


def resolve_allowed_tools(db: Session, repository, workspace_id) -> list[str]:
    """The VM spec-writer's tool surface, GOVERNED by atlas's agent control-plane (atlas #489)
    instead of a hardcoded list: resolve the ``spec_writer`` agent's effective ``tool_policy``
    (role-inherited ros MCP capabilities via ``agent_registry.get_effective_config``), keep only
    READS (delegation ceiling #392 — a generous role can't make the spec agent a writer; the
    driver's PreToolUse hook is the runtime backstop), map ros names → the SDK's ``mcp__atlas__*``
    form, and union the fixed execution tools. Tracker (linear/jira) read tools arrive with the
    tracker MCP wiring (P4). Never blocks a run — control-plane failure falls back to exec-only."""
    ros: list[str] = []
    try:
        from . import agent_registry
        from ..models.workspace import Workspace
        ws = getattr(repository, "workspace", None) or (
            db.query(Workspace).filter(Workspace.id == workspace_id).first() if workspace_id else None)
        cfg = agent_registry.get_effective_config(db, ws, repository, "spec_writer")
        if cfg and cfg.tool_policy:
            ros = [t for t in cfg.tool_policy if _ros_is_read(t)]
    except Exception:  # control-plane resolution must never break drafting
        ros = []
    atlas_tools = [f"mcp__atlas__{t}" for t in ros]
    seen: set = set()
    out: list[str] = []
    for t in [*_SDK_EXEC_TOOLS, *atlas_tools]:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


# ── Scan source: the repo to clone + read for grounding (independent of the owning project) ──────

def resolve_skills(db: Session, workspace_id, slugs: Optional[list] = None) -> list:
    """Active workspace skills as ``[{slug, skillMd}]`` for the VM's ~/.claude/skills (atlas #634).

    ``slugs`` (picked in the chat composer) narrows to just those; None = all active workspace skills
    (the baseline). Best-effort — a lookup failure just means the agent runs without extra skills."""
    if not workspace_id:
        return []
    try:
        from ..models.skill import Skill, render_skill_md
        q = db.query(Skill).filter(Skill.workspace_id == workspace_id, Skill.is_active.is_(True))
        if slugs:
            q = q.filter(Skill.slug.in_([s for s in slugs if s]))
        return [{"slug": s.slug, "name": s.name, "description": s.description,
                 "skillMd": render_skill_md(s.name, s.description, s.body)}
                for s in q.all()]
    except Exception:
        return []


def _workspace_git_token(db: Session, workspace_id) -> Optional[str]:
    from . import github_install
    try:
        wt = github_install.workspace_token(db, workspace_id) if workspace_id else None
        return wt[0] if wt else None
    except Exception:  # optional — public repos clone without a token
        return None


def resolve_scan_sources(db: Session, document: Document, repository) -> list[dict]:
    """The repos the spec-writer VM should clone + read for GROUNDING (atlas #501/#502) — decoupled
    from the doc's owning project. Returns an ordered LIST: the OWNING project's repo FIRST (the base,
    when the spec belongs to a project), then each ATTACHED scan repo (``documents.scan_repos``; the
    legacy single ``scan_github_*`` is honored when the list is empty). Each entry is
    ``{repo_url, git_token, branch, workspace_id, full_name}``. Empty → nothing to scan. The caller
    clones ``[0]`` as the primary and the rest as extra repos."""
    sources: list[dict] = []
    seen: set = set()

    def add(url, ws_id, branch, full_name):
        if not url or url in seen:
            return
        seen.add(url)
        sources.append({
            "repo_url": url, "git_token": _workspace_git_token(db, ws_id),
            "branch": branch or None, "workspace_id": ws_id, "full_name": full_name or "",
        })

    if repository is not None and getattr(repository, "github_url", None):
        add(repository.github_url, getattr(repository, "workspace_id", None),
            getattr(repository, "github_default_branch", None), getattr(repository, "full_name", "") or "")

    ws_id = getattr(document, "workspace_id", None) or getattr(repository, "workspace_id", None)
    lst = getattr(document, "scan_repos", None) or []
    for r in lst if isinstance(lst, list) else []:
        if isinstance(r, dict) and r.get("github_url"):
            label = f"{r.get('owner', '') or ''}/{r.get('repo', '') or ''}".strip("/")
            add(r["github_url"], ws_id, r.get("branch"), label)

    if not lst and getattr(document, "scan_github_url", None):  # legacy single (atlas #501)
        label = (f"{getattr(document, 'scan_github_owner', '') or ''}/"
                 f"{getattr(document, 'scan_github_repo', '') or ''}").strip("/")
        add(document.scan_github_url, ws_id, getattr(document, "scan_github_branch", None), label)

    return sources


def resolve_scan_source(db: Session, document: Document, repository) -> Optional[dict]:
    """The PRIMARY repo to scan (the first of :func:`resolve_scan_sources`), or ``None``. Kept for
    callers that only need one clone target."""
    srcs = resolve_scan_sources(db, document, repository)
    return srcs[0] if srcs else None


# ── 1. Emit CLAUDE.md from atlas context ────────────────────────────────────────────────────────

def build_project_memory(db: Session, repository, document: Document) -> str:
    """Render atlas's durable context into a CLAUDE.md-shaped system prompt for THIS run — projected
    fresh each turn (atlas is the source of truth; the VM never persists memory)."""
    # Name every repo in scope (atlas #501/#502): the owning project's repo + any attached scan repos.
    # freestyle-svc appends the concrete in-VM paths of the extra repos; here we just name them.
    labels = [s.get("full_name") for s in resolve_scan_sources(db, document, repository) if s.get("full_name")]
    if labels:
        repo_clause = (f"for `{labels[0]}`" if len(labels) == 1
                       else "across these repositories: " + ", ".join(f"`{l}`" for l in labels))
    else:
        repo_clause = ""
    parts: list[str] = [
        "# Project memory (assembled by atlas — treat THIS as authoritative, not the repo's own files)\n",
        f"You are drafting/refining the spec **{document.title}** {repo_clause}.\n".replace("  ", " "),
    ]

    answered = spec_questions.answered_pairs(db, document.id)
    if answered:
        parts.append("## Decisions already made (honor these; do not re-ask)")
        parts.extend(f"- **{a['question']}** → {a['answer']}" for a in answered)
        parts.append("")

    # Convention/architecture/memory docs to inject — scoped to the owning project when there is
    # one (a project-less scan spec has no such project docs to pull).
    conv = (
        db.query(Document)
        .filter(Document.repository_id == repository.id)
        .filter(Document.category_slug.in_(["conventions", "architecture", "agent-memory"]))
        .all()
        if repository is not None and hasattr(Document, "category_slug") else []
    )
    for d in conv:
        body = _current_text(db, d)
        if body:
            parts.append(f"## {d.title}\n{body}\n")

    # Authored glossary — the workspace's canonical terminology (atlas #687). Relevance keys off the
    # doc's current text so the VM chat + SDK draft use the established terms. Fail-open.
    try:
        from . import glossary_grounding
        ws_id = getattr(repository, "workspace_id", None) or getattr(document, "workspace_id", None)
        _gloss = glossary_grounding.build_block(
            db, workspace_id=ws_id, scope_text=_current_text(db, document) or document.title,
            repository=repository)
        if _gloss:
            parts.append("## " + _gloss)
    except Exception:  # pragma: no cover - grounding is best-effort
        pass

    # TODO: tech-stack summary + related reference specs once those helpers exist.
    return "\n".join(parts).strip() + "\n"


def _current_text(db: Session, document: Document) -> str:
    from ..models.document import DocumentRevision
    if not document.current_revision_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == document.current_revision_id).first()
    if not rev:
        return ""
    return (getattr(rev, "content_text", None) or getattr(rev, "content", None) or "").strip()


# ── 2. MCP tool sources (remote-http configs the in-VM SDK consumes) ─────────────────────────────

def _atlas_mcp_server(run_token: str) -> dict:
    """Our own `ros` MCP over HTTP so the agent can pull grounding it already has tools for.
    ``run_token`` = a short-lived, run-scoped bearer authorizing ONLY this workspace/repo's reads."""
    return {
        "type": "http",
        "url": getattr(settings, "ATLAS_MCP_URL", "") or "http://mcp.internal/mcp",  # TODO: real internal URL
        "headers": {"Authorization": f"Bearer {run_token}"},
    }


def _tracker_mcp_servers(db: Session, workspace_id) -> dict[str, dict]:
    """Read-only Linear/Jira MCP servers authed with the WORKSPACE's own token (headless → PAT/API
    token, never interactive OAuth). ``{}`` until per-workspace tracker creds storage exists."""
    servers: dict[str, dict] = {}
    for provider, c in (_resolve_tracker_creds(db, workspace_id) or {}).items():
        servers[provider] = {"type": "http", "url": c["url"],
                             "headers": {"Authorization": f"Bearer {c['token']}"}}
    return servers


def _resolve_tracker_creds(db: Session, workspace_id) -> dict[str, dict]:
    """TODO (P4): per-workspace tracker MCP creds (encrypted at rest). Empty until that lands."""
    return {}


# ── 3+4. Delegate one turn to a Freestyle VM ─────────────────────────────────────────────────────

def run_spec_writer_sdk(
    db: Session,
    repository,
    document: Document,
    *,
    user_prompt: str,
    workspace_id,
    run_token: str,
    anthropic_api_key: str,
    model: Optional[str],
    repo_url: str,
    ref: Optional[str] = None,
    git_token: Optional[str] = None,
    subdir: Optional[str] = None,
    extra_repos: Optional[list] = None,  # additional repos to clone + scan (atlas #502)
    reuse_vm_id: Optional[str] = None,
    session_id: Optional[str] = None,
    keep_warm: bool = False,
    router: bool = False,
    skill_slugs: Optional[list] = None,   # chat-selected skills (atlas #634 P2); None = all active
    http_timeout: Optional[float] = None,
) -> dict:
    """Run one spec-writer turn in a Freestyle VM and return ``{ok, spec, frames, vm_id, error}``.

    Assembles the injected memory + read-only MCP tool sources here, then hands execution to
    freestyle-svc. ``vm_id`` is returned so a chat session can warm-reuse the VM next turn (pass it
    back as ``reuse_vm_id`` with ``keep_warm=True``); correctness never depends on that (the durable
    session store + resume — P2 — let any VM continue)."""
    memory = build_project_memory(db, repository, document)
    if router:  # agent-native: let the agent self-route (edit / plan / answer) via its tools
        memory = memory + _ROUTER_GUIDANCE
    mcp_servers: dict = {"atlas": _atlas_mcp_server(run_token)}
    mcp_servers.update(_tracker_mcp_servers(db, workspace_id))

    # Bound the turn: cap the VM poll deadline AND the HTTP wait (with a small margin so the VM's own
    # "timed out" result returns rather than the HTTP call erroring). A bad turn → fast fallback.
    # Route the VM's LLM calls through the spend proxy with THIS workspace's virtual key (atlas #496)
    # so VM spend is metered + budget-enforced like api-process calls. The VM runs off-Railway, so it
    # uses the PUBLIC proxy URL. Falls back to the resolved key when the proxy/key isn't available.
    vm_key, vm_base = anthropic_api_key, None
    from . import llm_proxy
    if llm_proxy.enabled() and settings.LLM_PROXY_PUBLIC_URL and workspace_id:
        from . import llm_budget
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        ws_vkey = llm_budget.workspace_virtual_key(ws) if ws else None
        if ws_vkey:
            vm_key = ws_vkey
            vm_base = settings.LLM_PROXY_PUBLIC_URL.rstrip("/") + "/anthropic"

    turn_s = http_timeout or _TURN_TIMEOUT_S
    result = freestyle_client.run_agent_turn(
        user_prompt=user_prompt,
        system_prompt=memory,
        anthropic_api_key=vm_key,
        anthropic_base_url=vm_base,
        model=model,
        repo_url=repo_url,
        git_token=git_token,
        ref=ref,
        subdir=subdir,
        extra_repos=extra_repos or None,
        allowed_tools=resolve_allowed_tools(db, repository, workspace_id),
        # Claude-parity auto-invoke (atlas #634): make ALL active workspace skills AVAILABLE (the VM
        # gets a lightweight name+description catalog + each SKILL.md on disk to Read on demand), and
        # mark the chat-SELECTED ones as forced (injected in full = "apply these").
        skills=resolve_skills(db, workspace_id),
        forced_skill_slugs=[s for s in (skill_slugs or []) if s],
        mcp_servers=mcp_servers,
        reuse_vm_id=reuse_vm_id,
        session_id=session_id,
        keep_warm=keep_warm,
        run_id=str(getattr(document, "id", "")),
        timeout_ms=int(turn_s * 1000),
        http_timeout=turn_s + 30.0,
    )
    if result is None:
        return {"ok": False, "spec": "", "plan": None, "frames": [], "vm_id": None, "session_id": None,
                "error": "freestyle-svc unavailable or disabled (FREESTYLE_SERVICE_URL unset)"}
    return {"ok": bool(result.get("ok")), "spec": result.get("spec", ""),
            "plan": result.get("plan"), "frames": _normalize_frames(result.get("frames")),
            "vm_id": result.get("vmId"), "session_id": result.get("sessionId"),
            "error": result.get("error")}
