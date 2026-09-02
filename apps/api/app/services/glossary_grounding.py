"""Glossary-grounded generation (atlas #687) — the single source that injects a workspace's authored
glossary into every doc-generation prompt.

Given the text being generated/edited, it loads the workspace's authored ``term_definitions`` (per the
resolved policy scope), keeps only the terms RELEVANT to that text, adds the confirmed canonical
aliases (so the writer uses "Order Management System", never coins "OMS"), and renders a hard- or
soft-binding block the prompt prepends. All behaviour is workspace-configurable via GraphQualityConfig
(#638). Fail-open: any error → "" so grounding can never block generation.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_CAP = 40            # max terms injected (even in 'all' mode) — keep the prompt bounded
_ALIAS_CAP = 30
_DEF_CHARS = 160


def _load_defs(db: Session, workspace_id, scope: str) -> list[tuple]:
    """Authored definitions for the workspace as (label, definition, status), by the scope rule:
    verified_only → only verified; verified_else_all → verified if any exist, else all; all → all."""
    from ..models.term_definition import TermDefinition
    q = (db.query(TermDefinition.label, TermDefinition.definition, TermDefinition.status)
         .filter(TermDefinition.workspace_id == workspace_id)
         .order_by(TermDefinition.label.asc()))
    rows = q.all()
    if not rows:
        return []
    verified = [r for r in rows if r[2] == "verified"]
    if scope == "verified_only":
        return verified
    if scope == "verified_else_all":
        return verified if verified else rows
    return rows  # "all"


def _all_aliases(db: Session, workspace_id) -> list[tuple]:
    """All confirmed merges as (canonical_label, alias_label). [] on any read error."""
    try:
        rows = db.execute(text(
            "select canonical_label, alias_label from term_aliases where workspace_id = :ws"),
            {"ws": str(workspace_id)}).fetchall()
    except Exception:  # pragma: no cover - alias lookup must never break grounding
        return []
    return [(c, a) for c, a in rows if c and a]


def _relevant(defs: list[tuple], scope_text: str, alias_map: dict) -> list[tuple]:
    """Keep terms whose label — OR any of its confirmed synonyms — appears (case-insensitive) in the
    text being generated/edited. Considering aliases means a doc that uses a synonym still pulls in the
    canonical definition (so we can steer it back to the canonical term)."""
    low = (scope_text or "").lower()
    if not low:
        return []
    out = []
    for d in defs:
        lbl = (d[0] or "").lower()
        if not lbl:
            continue
        if lbl in low or any(a in low for a in alias_map.get(lbl, ())):
            out.append(d)
    return out


def _render(defs: list[tuple], aliases: list[tuple], binding: str) -> str:
    lines = "\n".join(f"- **{lbl}** — {(d or '').strip()[:_DEF_CHARS]}" for lbl, d, _ in defs[:_CAP])
    if binding == "hard":
        head = ("Established terminology for this workspace — you MUST use these terms with these EXACT "
                "meanings and MUST NOT coin synonyms for a concept already named here. If the content "
                "genuinely conflicts with a definition, keep the canonical term and note the conflict "
                "rather than silently diverging:")
    else:
        head = ("Established terminology for this workspace — prefer these terms with these meanings over "
                "coining new ones:")
    block = head + "\n" + lines
    if aliases:
        pairs = "\n".join(f"- use **{canon}** (not \"{alias}\")" for canon, alias in aliases[:_ALIAS_CAP])
        block += "\n\nCanonical forms — use the first, not the second:\n" + pairs
    return block


def build_block(db: Session, *, workspace_id: Optional[str], scope_text: str = "",
                repository=None) -> str:
    """The glossary grounding block to prepend to a generation prompt, or "" (off / nothing relevant /
    error). ``scope_text`` is the text being generated or edited (brief + retrieved context for a draft;
    the current doc + instruction for a refine) — used to select relevant terms."""
    try:
        from ..models.graph_quality_config import resolve_graph_quality_policy
        # ws_id: explicit, else the repository's workspace (repo-bound specs).
        ws_id = workspace_id or getattr(repository, "workspace_id", None)
        if not ws_id:
            return ""
        policy = resolve_graph_quality_policy(db, repository=repository) if repository is not None \
            else _ws_policy(db, ws_id)
        mode = policy.get("glossary_grounding", "relevant")
        if mode == "off":
            return ""
        defs = _load_defs(db, ws_id, policy.get("glossary_scope", "verified_else_all"))
        if not defs:
            return ""
        include_aliases = policy.get("glossary_include_aliases", True)
        all_aliases = _all_aliases(db, ws_id) if include_aliases else []
        # canonical-label(lower) → its synonym forms, for alias-aware relevance.
        alias_map: dict = {}
        for canon, alias in all_aliases:
            alias_map.setdefault(canon.lower(), []).append(alias.lower())
        if mode == "relevant":
            defs = _relevant(defs, scope_text, alias_map)
            if not defs:
                return ""
        low = (scope_text or "").lower()
        aliases = [(c, a) for c, a in all_aliases
                   if not low or c.lower() in low or a.lower() in low] if all_aliases else []
        return _render(defs, aliases, policy.get("glossary_binding", "hard"))
    except Exception:  # pragma: no cover - grounding is best-effort
        logger.debug("glossary grounding failed", exc_info=True)
        return ""


def _ws_policy(db: Session, workspace_id) -> dict:
    """Resolve the policy for a repo-LESS workspace spec (the resolver takes a workspace object)."""
    from ..models.graph_quality_config import resolve_graph_quality_policy
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    return resolve_graph_quality_policy(db, workspace=ws)
