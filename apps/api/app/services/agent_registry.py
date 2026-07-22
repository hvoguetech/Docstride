"""Agent registry + effective-config resolution (spec 6162984c, M1).

Two jobs, both read-only composition over primitives that already exist:

1. **Catalog** — merge the code built-ins (``agent_definition.BUILTIN_AGENTS``) with a
   workspace's override/custom rows (a row with the same ``key`` overrides the built-in).
2. **Effective config** — the single object the runtime consumes and the catalog UI previews:
   the resolved prompt (via ``prompt_registry``, per-repo aware), the materialized skills, the
   resolved model, and the tool policy. No prompt/skill/model content is stored on the agent
   record — it is composed here so overrides (repo prompt override, workspace skill edits) flow
   through automatically.

This module does NOT execute anything or touch the live runtime; it only resolves config.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.agent_definition import AgentDefinition, BUILTIN_AGENTS
from ..models.skill import Skill
from ..models.workspace_llm import WorkspaceLLMConfig
from . import prompt_registry
from . import agent_role_registry


@dataclass
class ResolvedAgent:
    """An agent's binding (built-in default or workspace override), pre-composition."""
    key: str
    display_name: str
    description: str
    node_type: str
    enabled: bool
    runtime: str
    is_builtin: bool
    prompt_key: Optional[str]
    skill_slugs: list
    model: Optional[str]
    tool_policy: list
    role_key: Optional[str] = None


@dataclass
class EffectiveConfig:
    """What a runtime actually runs with — the composed, resolved config for one agent+scope."""
    agent: ResolvedAgent
    prompt: Optional[dict]      # {system, preamble, version, scope} — None if no prompt_key/unresolvable
    skills: list                # [{slug, name, body}]
    model: Optional[str]
    tool_policy: list


def _from_builtin(key: str, b: dict) -> ResolvedAgent:
    return ResolvedAgent(
        key=key, display_name=b["display_name"], description=b["description"],
        node_type=b["node_type"], enabled=True, runtime=b.get("runtime", "spec_agent"),
        is_builtin=True, prompt_key=b.get("prompt_key"), skill_slugs=[], model=None,
        tool_policy=list(b.get("tool_policy", [])),
        # A built-in agent's role defaults to its pipeline node_type (same-key built-in role).
        role_key=b["node_type"],
    )


def _from_row(row: AgentDefinition) -> ResolvedAgent:
    return ResolvedAgent(
        key=row.key, display_name=row.display_name, description=row.description or "",
        node_type=row.node_type, enabled=row.enabled, runtime=row.runtime,
        is_builtin=row.is_builtin, prompt_key=row.prompt_key,
        skill_slugs=list(row.skill_slugs or []), model=row.model,
        tool_policy=list(row.tool_policy or []),
        role_key=getattr(row, "role_key", None),
    )


def list_agents(db: Session, workspace) -> list[ResolvedAgent]:
    """The catalog for a workspace: the four built-ins merged with the workspace's rows (a row
    with a built-in's key overrides it; rows with other keys are custom agents)."""
    rows: dict = {}
    if workspace is not None:
        for r in db.query(AgentDefinition).filter(AgentDefinition.workspace_id == workspace.id).all():
            rows[r.key] = r
    agents = [
        _from_row(rows[key]) if key in rows else _from_builtin(key, b)
        for key, b in BUILTIN_AGENTS.items()
    ]
    agents.extend(_from_row(r) for key, r in rows.items() if key not in BUILTIN_AGENTS)
    return agents


def get_agent(db: Session, workspace, key: str) -> Optional[ResolvedAgent]:
    """One agent by key: the workspace override row if present, else the code built-in."""
    if workspace is not None:
        row = (
            db.query(AgentDefinition)
            .filter(AgentDefinition.workspace_id == workspace.id, AgentDefinition.key == key)
            .first()
        )
        if row is not None:
            return _from_row(row)
    if key in BUILTIN_AGENTS:
        return _from_builtin(key, BUILTIN_AGENTS[key])
    return None


def _resolve_model(db: Session, workspace, agent: ResolvedAgent) -> Optional[str]:
    """agent.model → workspace_llm_config.anthropic_model → platform default."""
    if agent.model:
        return agent.model
    if workspace is not None:
        cfg = (
            db.query(WorkspaceLLMConfig)
            .filter(WorkspaceLLMConfig.workspace_id == workspace.id)
            .first()
        )
        if cfg and cfg.anthropic_model:
            return cfg.anthropic_model
    return getattr(settings, "SPEC_EXTRACTION_MODEL", None)


def _materialize_skills(db: Session, workspace, slugs) -> list:
    """The attached workspace skills' content (reusing the Skill store), for the effective config."""
    if not slugs or workspace is None:
        return []
    rows = (
        db.query(Skill)
        .filter(
            Skill.workspace_id == workspace.id,
            Skill.slug.in_(list(slugs)),
            Skill.is_active.is_(True),
        )
        .all()
    )
    return [{"slug": s.slug, "name": s.name, "body": s.body} for s in rows]


def get_effective_config(db: Session, workspace, repository, key: str) -> Optional[EffectiveConfig]:
    """Resolve the full effective config for ``key`` at a (workspace, repo) scope.

    ``repository`` may be None (workspace-level preview); when set, the prompt resolves through
    the repo → workspace → platform → code override chain via ``prompt_registry``.
    """
    agent = get_agent(db, workspace, key)
    if agent is None:
        return None

    prompt = None
    if agent.prompt_key:
        try:
            rp = prompt_registry.resolve(db, agent.prompt_key, repository)
            prompt = {"system": rp.system, "preamble": rp.preamble, "version": rp.version, "scope": rp.scope}
        except KeyError:
            # An agent may point at a prompt key with no registered default yet (e.g. a not-yet
            # -built node prompt) — resolve to no prompt rather than raising; the node falls back.
            prompt = None

    # Effective capabilities: a governed role (assigned, non-'custom') supplies the tool policy the
    # agent inherits; otherwise the agent's own tool_policy stands. This is what makes roles govern
    # — editing a role's capabilities changes every agent on it.
    inherited = agent_role_registry.capabilities_for(db, workspace, agent.role_key)
    tool_policy = inherited if inherited is not None else list(agent.tool_policy)

    return EffectiveConfig(
        agent=agent,
        prompt=prompt,
        skills=_materialize_skills(db, workspace, agent.skill_slugs),
        model=_resolve_model(db, workspace, agent),
        tool_policy=tool_policy,
    )
