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


def is_enabled() -> bool:
    """Off unless the flag is on AND freestyle-svc is reachable (that's where the SDK runs)."""
    return bool(getattr(settings, "SPEC_WRITER_SDK_ENABLED", False)) and freestyle_client.is_enabled()


# Read-only tool surface handed to the in-VM SDK. The driver also defaults to reads and its
# PreToolUse hook denies anything mutating — this allow-list is the first gate.
ALLOWED_READ_TOOLS: list[str] = [
    "Read", "Grep", "Glob", "mcp__spec__emit_spec",
    # atlas `ros` MCP (grounding) — reads only.
    "mcp__atlas__assemble_context", "mcp__atlas__get_document", "mcp__atlas__list_documents",
    "mcp__atlas__get_prior_directions", "mcp__atlas__search_code",
    # tracker reads only (no create/update/transition).
    "mcp__linear__get_issue", "mcp__linear__list_issues", "mcp__linear__search_issues",
    "mcp__jira__getJiraIssue", "mcp__jira__searchJiraIssuesUsingJql",
]


# ── 1. Emit CLAUDE.md from atlas context ────────────────────────────────────────────────────────

def build_project_memory(db: Session, repository, document: Document) -> str:
    """Render atlas's durable context into a CLAUDE.md-shaped system prompt for THIS run — projected
    fresh each turn (atlas is the source of truth; the VM never persists memory)."""
    parts: list[str] = [
        "# Project memory (assembled by atlas — treat THIS as authoritative, not the repo's own files)\n",
        f"You are drafting/refining the spec **{document.title}** for `{getattr(repository, 'full_name', '')}`.\n",
    ]

    answered = spec_questions.answered_pairs(db, document.id)
    if answered:
        parts.append("## Decisions already made (honor these; do not re-ask)")
        parts.extend(f"- **{a['question']}** → {a['answer']}" for a in answered)
        parts.append("")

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
    reuse_vm_id: Optional[str] = None,
    session_id: Optional[str] = None,
    keep_warm: bool = False,
    http_timeout: float = 900.0,
) -> dict:
    """Run one spec-writer turn in a Freestyle VM and return ``{ok, spec, frames, vm_id, error}``.

    Assembles the injected memory + read-only MCP tool sources here, then hands execution to
    freestyle-svc. ``vm_id`` is returned so a chat session can warm-reuse the VM next turn (pass it
    back as ``reuse_vm_id`` with ``keep_warm=True``); correctness never depends on that (the durable
    session store + resume — P2 — let any VM continue)."""
    memory = build_project_memory(db, repository, document)
    mcp_servers: dict = {"atlas": _atlas_mcp_server(run_token)}
    mcp_servers.update(_tracker_mcp_servers(db, workspace_id))

    result = freestyle_client.run_agent_turn(
        user_prompt=user_prompt,
        system_prompt=memory,
        anthropic_api_key=anthropic_api_key,
        model=model,
        repo_url=repo_url,
        git_token=git_token,
        ref=ref,
        subdir=subdir,
        allowed_tools=ALLOWED_READ_TOOLS,
        mcp_servers=mcp_servers,
        reuse_vm_id=reuse_vm_id,
        session_id=session_id,
        keep_warm=keep_warm,
        run_id=str(getattr(document, "id", "")),
        http_timeout=http_timeout,
    )
    if result is None:
        return {"ok": False, "spec": "", "frames": [], "vm_id": None, "session_id": None,
                "error": "freestyle-svc unavailable or disabled (FREESTYLE_SERVICE_URL unset)"}
    return {"ok": bool(result.get("ok")), "spec": result.get("spec", ""),
            "frames": result.get("frames", []), "vm_id": result.get("vmId"),
            "session_id": result.get("sessionId"), "error": result.get("error")}
