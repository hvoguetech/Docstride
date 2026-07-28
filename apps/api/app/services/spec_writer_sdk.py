"""Spec writer via the Claude Agent SDK — GATED PROTOTYPE (atlas, spec-writer SDK path).

This is the agentic spec-writer path proposed in the design thread: instead of the single-shot
`stream_llm` call, run the spec writer through the Claude Agent SDK so the model can GROUND the
spec by reading real context through tools:

  • atlas's own `ros` MCP  — assemble_context / get_document / list_documents / get_prior_directions
                             / search_code (the durable, governed project memory we already have)
  • a read-only Linear/Jira MCP — pull the linked ticket's context (per-workspace PAT, headless)
  • the repo itself       — built-in Read / Grep / Glob over a checkout (cwd)

Design invariants (see the thread):
  • atlas is the SOURCE OF TRUTH for memory. We EMIT a CLAUDE.md string from atlas context and
    inject it as the system prompt (no reliance on VM-local files that evaporate).
  • READ-ONLY. `allowed_tools` is locked to reads and a PreToolUse hook denies anything mutating —
    write-back / tracker sync stays in the deterministic integration layer, not the LLM loop.
  • ISOLATION. Tracker creds are resolved PER WORKSPACE and injected per run; we do NOT load the
    user's repo CLAUDE.md (`setting_sources=[]`).
  • The final spec is captured via an in-process `emit_spec` tool, not scraped from prose.

NOT WIRED IN / NOT RUNNABLE YET. Prerequisites before this can execute:
  1. `pip install claude-agent-sdk` in apps/api AND the Claude Code runtime available on the worker.
  2. A repo checkout path to pass as `cwd` (the build sandbox already clones repos — reuse that).
  3. Per-workspace tracker MCP creds storage (see `_tracker_mcp_servers` TODO).
  4. `ATLAS_MCP_URL` + a scoped run token so the agent can reach our own `ros` MCP.
Gate with `SPEC_WRITER_SDK_ENABLED` (read via getattr so we needn't touch config.py to prototype).

The SDK's exact option/hook signatures should be pinned to the installed version — the shapes below
match the current Agent SDK (query() + ClaudeAgentOptions + create_sdk_mcp_server/@tool + HookMatcher).
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.document import Document
from . import spec_questions


def is_enabled() -> bool:
    """Feature flag — off unless explicitly enabled (and only meaningful once deps are present)."""
    return bool(getattr(settings, "SPEC_WRITER_SDK_ENABLED", False))


# ── 1. Emit CLAUDE.md from atlas context ────────────────────────────────────────────────────────

def build_project_memory(db: Session, repository, document: Document) -> str:
    """Render atlas's durable context into a CLAUDE.md-shaped system prompt for THIS run.

    Sources (all already in atlas — this just projects them into the prompt, fresh per run):
      • conventions/architecture docs (a designated category) for the repo,
      • answered clarifying questions (recorded decisions) for related specs,
      • the spec being drafted (title + current draft, if any).
    Keep it tight — every line here is context the model pays for on each turn.
    """
    parts: list[str] = [
        "# Project memory (assembled by atlas — treat THIS as authoritative, not the repo's own files)\n",
        f"You are drafting/refining the spec **{document.title}** for `{getattr(repository, 'full_name', '')}`.\n",
    ]

    # Recorded decisions: answered clarifying questions for this doc (the guided loop's output).
    answered = spec_questions.answered_pairs(db, document.id)
    if answered:
        parts.append("## Decisions already made (honor these; do not re-ask)")
        parts.extend(f"- **{a['question']}** → {a['answer']}" for a in answered)
        parts.append("")

    # Conventions/architecture docs for the repo (a governed, human-editable category in atlas).
    conv = (
        db.query(Document)
        .filter(Document.repository_id == repository.id)
        .filter(Document.category_slug.in_(["conventions", "architecture", "agent-memory"]))
        .all()
        if hasattr(Document, "category_slug") else []
    )
    for d in conv:
        body = _current_text(db, d)
        if body:
            parts.append(f"## {d.title}\n{body}\n")

    # TODO: tech-stack summary + related reference specs (titles/summaries) once those helpers exist.
    return "\n".join(parts).strip() + "\n"


def _current_text(db: Session, document: Document) -> str:
    """Best-effort current revision text for a doc (markdown preferred)."""
    from ..models.document import DocumentRevision
    if not document.current_revision_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == document.current_revision_id).first()
    if not rev:
        return ""
    return (getattr(rev, "content_text", None) or getattr(rev, "content", None) or "").strip()


# ── 2. MCP server wiring (atlas ros MCP + read-only tracker MCP) ──────────────────────────────────

def _atlas_mcp_server(run_token: str) -> dict:
    """Our own `ros` MCP over HTTP, so the agent can pull grounding it already has tools for.

    run_token = a short-lived, run-scoped bearer that authorizes ONLY this workspace/repo's reads.
    """
    return {
        "type": "http",
        "url": getattr(settings, "ATLAS_MCP_URL", "http://mcp.internal/mcp"),  # TODO: real internal URL
        "headers": {"Authorization": f"Bearer {run_token}"},
    }


def _tracker_mcp_servers(db: Session, workspace_id) -> dict[str, dict]:
    """Read-only Linear/Jira MCP servers, authed with the WORKSPACE's own token (headless → PAT/API
    token, never interactive OAuth). Returns {} when the workspace hasn't connected a tracker.

    TODO: resolve per-workspace tracker creds from storage (mirror `ai_stage_resolver`'s per-workspace
    pattern; store encrypted). Shape shown for the hosted remote MCP servers.
    """
    servers: dict[str, dict] = {}
    creds = _resolve_tracker_creds(db, workspace_id)  # TODO: implement — returns {provider: token, url}
    for provider, c in (creds or {}).items():
        servers[provider] = {  # provider ∈ {"linear","jira"} → tool namespace mcp__linear__* / mcp__jira__*
            "type": "http",
            "url": c["url"],
            "headers": {"Authorization": f"Bearer {c['token']}"},
        }
    return servers


def _resolve_tracker_creds(db: Session, workspace_id) -> dict[str, dict]:
    """TODO: per-workspace tracker MCP creds (encrypted at rest). Empty until that storage exists."""
    return {}


# ── 3. Read-only guard: allowed tools + a PreToolUse hook that logs every call to the timeline ────

# Built-in repo tools we permit (all read-only). Bash/Write/Edit are intentionally excluded.
_REPO_READ_TOOLS = ["Read", "Grep", "Glob"]

# MCP tools are namespaced `mcp__<server>__<tool>`. Allow only read-shaped names; the hook is the
# defense-in-depth backstop that denies anything mutating even if a server exposes it.
_READ_TOOL_PREFIXES = ("get_", "list_", "search", "read", "assemble_", "find_", "fetch")
_MUTATING_HINTS = ("create", "update", "delete", "close", "add", "move", "set_", "write", "edit",
                   "promote", "attach", "link", "comment", "transition", "mark_")


def _looks_read_only(tool_name: str) -> bool:
    leaf = tool_name.split("__")[-1].lower()
    if any(h in leaf for h in _MUTATING_HINTS):
        return False
    return leaf in ("read", "grep", "glob") or leaf.startswith(_READ_TOOL_PREFIXES)


def _make_pre_tool_use_hook(emit_event: Callable[[str, dict], None]):
    """A PreToolUse hook: record every tool call into the run timeline, and DENY mutating tools.

    `emit_event(kind, payload)` writes an AgentTraceEvent (the same timeline the run-stream reads),
    so every MCP/tool call the spec writer makes is auditable per run.
    """
    async def _hook(input_data: dict, tool_use_id: Optional[str], context: Any) -> dict:
        tool_name = input_data.get("tool_name", "")
        tool_input = input_data.get("tool_input", {})
        allow = _looks_read_only(tool_name)
        emit_event("tool_call", {
            "tool": tool_name, "input": tool_input, "allowed": allow, "tool_use_id": tool_use_id,
        })
        if allow:
            return {}  # no decision → proceed
        # Deny: keep the spec writer strictly read-only; writes belong to the sync layer.
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"spec-writer is read-only; blocked mutating tool '{tool_name}'",
            }
        }
    return _hook


# ── 4. The run ────────────────────────────────────────────────────────────────────────────────────

async def run_spec_writer_sdk(
    db: Session,
    repository,
    document: Document,
    *,
    user_prompt: str,
    workspace_id,
    run_token: str,
    repo_checkout: str,
    model: str,
    api_key: str,
    on_delta: Optional[Callable[[str], None]] = None,
    emit_event: Optional[Callable[[str, dict], None]] = None,
) -> str:
    """Run the agentic spec writer and return the final spec markdown.

    Streams reasoning via `on_delta` (wire into the existing run-stream), logs every tool call via
    `emit_event`, and captures the deliverable through the in-process `emit_spec` tool.
    """
    # Lazy import so this module is inert (and prod-safe) until the SDK is actually installed.
    try:
        from claude_agent_sdk import (
            query, ClaudeAgentOptions, create_sdk_mcp_server, tool, HookMatcher,
        )
    except ImportError as e:  # pragma: no cover - prototype guard
        raise RuntimeError(
            "claude-agent-sdk is not installed — this path is a prototype; "
            "run the single-shot stream_llm spec writer instead."
        ) from e

    emit_event = emit_event or (lambda *_: None)
    memory = build_project_memory(db, repository, document)

    # In-process tool the agent calls exactly once to hand back the finished spec (clean capture).
    captured: dict[str, str] = {}

    @tool("emit_spec", "Return the FINAL spec as markdown. Call this exactly once when done.",
          {"markdown": str})
    async def emit_spec(args: dict) -> dict:
        captured["spec"] = args.get("markdown", "")
        return {"content": [{"type": "text", "text": "spec captured"}]}

    emitter = create_sdk_mcp_server(name="spec", version="0.1.0", tools=[emit_spec])

    mcp_servers: dict[str, Any] = {
        "atlas": _atlas_mcp_server(run_token),
        "spec": emitter,  # in-process
        **_tracker_mcp_servers(db, workspace_id),  # linear/jira, read-only, per-workspace
    }

    allowed_tools = [
        *_REPO_READ_TOOLS,
        "mcp__spec__emit_spec",
        # atlas read tools (namespaced) — the hook still backstops anything mutating.
        "mcp__atlas__assemble_context", "mcp__atlas__get_document", "mcp__atlas__list_documents",
        "mcp__atlas__get_prior_directions", "mcp__atlas__search_code",
        # tracker reads (only these; no create/update/transition).
        "mcp__linear__get_issue", "mcp__linear__list_issues", "mcp__linear__search_issues",
        "mcp__jira__getJiraIssue", "mcp__jira__searchJiraIssuesUsingJql",
    ]

    options = ClaudeAgentOptions(
        model=model,
        system_prompt={"type": "preset", "preset": "claude_code", "append": memory},
        allowed_tools=allowed_tools,
        mcp_servers=mcp_servers,
        cwd=repo_checkout,                # built-in Read/Grep/Glob operate here
        setting_sources=[],               # ISOLATION: do NOT load the user's repo CLAUDE.md/settings
        permission_mode="default",
        max_turns=int(getattr(settings, "SPEC_WRITER_SDK_MAX_TURNS", 12)),
        hooks={"PreToolUse": [HookMatcher(matcher="*", hooks=[_make_pre_tool_use_hook(emit_event)])]},
        env={"ANTHROPIC_API_KEY": api_key},
    )

    async for message in query(prompt=user_prompt, options=options):
        # Stream assistant text/reasoning into the run timeline (adapt to the real message shapes).
        text = _extract_text(message)
        if text and on_delta:
            on_delta(text)

    if not captured.get("spec"):
        raise RuntimeError("spec writer finished without calling emit_spec — no spec captured")
    return captured["spec"]


def _extract_text(message: Any) -> str:
    """Pull streamable assistant text out of an SDK message (shape depends on SDK version)."""
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "")
            for b in content
        )
    return ""
