"""GraphQualityConfig — the knowledge-graph quality & governance POLICY per scope (atlas #638, part of
#629). Graduates the previously-hardcoded detection knobs (dedup confidence floor, candidate recall,
evidence floor, confidence-band cut-offs, conflict sensitivity) into a typed, human-editable settings
block that Atlas resolves and passes to graph-svc's dedup/conflict detection.

Resolution mirrors ``resolve_ci_gate_mode`` in ``models/ci.py`` — ONE resolver, ``repo → workspace →
system default`` — but here the "value" is a whole policy block, so the resolver fills each field from
the first scope that sets it (repo overrides workspace overrides the system defaults). Per the
workspace-first program the workspace layer is what's edited today; the repository row/override is wired
in the schema + resolver for a later slice.

Guardrail (atlas #638): confidence gates *visibility/ordering only* — it must NEVER gate auto-apply.
Merges and conflict-resolutions stay human-applied via governance proposals ([[accountability-sits-with-
humans]]). Every change writes actor + reason to :class:`GraphQualityConfigAudit`.
"""

import uuid

from sqlalchemy import (
    Column, String, Integer, Boolean, Numeric, Text, DateTime, ForeignKey,
    UniqueConstraint, Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func

from ..core.database import Base

# System defaults — the ultimate fallback (mirror the graph-svc constants they replace). A scope row
# leaves a knob NULL to inherit; the resolver coalesces NULLs against these.
GRAPH_QUALITY_DEFAULTS: dict = {
    # Precision-first defaults (atlas #673): floors at 0.8 so only high-confidence suggestions surface —
    # the 0.6 default flooded the panel with low-confidence false positives. Owners can lower per-workspace.
    "dedup_confidence_floor": 0.8,      # dedup.py _MIN_CONFIDENCE — below it a merge isn't surfaced
    "dedup_jaccard": 0.6,               # dedup.py candidate recall — token-overlap threshold (tighter blocking)
    "dedup_acronym_blocking": True,     # dedup.py acronym block (OMS ↔ Order Management System)
    "dedup_containment_blocking": True, # dedup.py containment block (one label inside the other)
    "min_docs": 2,                      # evidence floor — a term must span this many docs to be a candidate
    "band_high": 0.85,                  # scoring.py HIGH — ≥ this confidence bands as "high"
    "conflict_confidence_floor": 0.8,   # conflict.py _MIN_CONFIDENCE — conflict sensitivity
    # Glossary-grounded generation (atlas #686/#687) — how the authored glossary shapes doc generation:
    "glossary_grounding": "relevant",   # off | relevant (only terms in the doc/brief) | all (up to a cap)
    "glossary_scope": "verified_else_all",  # verified_only | verified_else_all | all — which definitions ground
    "glossary_binding": "hard",         # soft (prefer these terms) | hard (MUST use them, flag conflicts)
    "glossary_include_aliases": True,   # also inject canonical forms (use 'Order Management System', not 'OMS')
    "glossary_autocheck": True,         # after generate/refine, flag glossary conflicts as open questions (#688)
    "glossary_autopropose": False,      # after generate, propose definitions for novel terms (#689) — opt-in
}

# Allowed values for the string-enum knobs (validated at the API layer).
GRAPH_QUALITY_ENUMS: dict = {
    "glossary_grounding": ("off", "relevant", "all"),
    "glossary_scope": ("verified_only", "verified_else_all", "all"),
    "glossary_binding": ("soft", "hard"),
}

# Editable knobs (the keys clients may set / the resolver understands). Kept explicit so the API can
# validate + the audit can diff without leaking non-policy columns.
GRAPH_QUALITY_FIELDS: tuple = tuple(GRAPH_QUALITY_DEFAULTS.keys())

# Per-knob validation bounds (min, max) for the numeric floors/thresholds. Booleans/ints validated inline.
GRAPH_QUALITY_BOUNDS: dict = {
    "dedup_confidence_floor": (0.0, 1.0),
    "dedup_jaccard": (0.0, 1.0),
    "band_high": (0.0, 1.0),
    "conflict_confidence_floor": (0.0, 1.0),
    "min_docs": (1, 20),
}


class GraphQualityConfig(Base):
    """One policy row per scope — exactly one of ``workspace_id`` / ``repository_id`` is set. NULL knobs
    inherit from the next scope down (repo → workspace → :data:`GRAPH_QUALITY_DEFAULTS`)."""

    __tablename__ = "graph_quality_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Scope: workspace-level policy (owner-set) OR a repository override (maintainer-set, later slice).
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True,
    )

    # Knobs — all nullable so a row can override just some of them (NULL ⇒ inherit).
    dedup_confidence_floor = Column(Numeric(3, 2), nullable=True)
    dedup_jaccard = Column(Numeric(3, 2), nullable=True)
    dedup_acronym_blocking = Column(Boolean, nullable=True)
    dedup_containment_blocking = Column(Boolean, nullable=True)
    min_docs = Column(Integer, nullable=True)
    band_high = Column(Numeric(3, 2), nullable=True)
    conflict_confidence_floor = Column(Numeric(3, 2), nullable=True)
    # Glossary-grounded generation knobs (atlas #687) — NULL ⇒ inherit.
    glossary_grounding = Column(String(20), nullable=True)
    glossary_scope = Column(String(20), nullable=True)
    glossary_binding = Column(String(10), nullable=True)
    glossary_include_aliases = Column(Boolean, nullable=True)
    glossary_autocheck = Column(Boolean, nullable=True)
    glossary_autopropose = Column(Boolean, nullable=True)

    updated_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_graph_quality_config_workspace"),
        UniqueConstraint("repository_id", name="uq_graph_quality_config_repository"),
    )

    def overrides(self) -> dict:
        """The knobs this row actually sets (non-NULL), as plain Python scalars."""
        out: dict = {}
        for f in GRAPH_QUALITY_FIELDS:
            v = getattr(self, f, None)
            if v is None:
                continue
            out[f] = _coerce(f, v)
        return out

    def __repr__(self) -> str:
        scope = f"ws={self.workspace_id}" if self.workspace_id else f"repo={self.repository_id}"
        return f"<GraphQualityConfig({scope})>"


class GraphQualityConfigAudit(Base):
    """Append-only trail of policy changes — actor + reason + the before/after diff (atlas #638 guardrail:
    "every policy-relaxing change writes actor + reason to the audit log")."""

    __tablename__ = "graph_quality_config_audits"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    repository_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    changed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason = Column(Text, nullable=True)
    changes = Column(JSONB, nullable=True)   # {field: {"from": <prev>, "to": <new>}} — the applied diff
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_graph_quality_audit_ws_created", "workspace_id", "created_at"),
    )


def _coerce(field: str, value):
    """Numeric knobs come back as Decimal from the DB — normalise to float/int/bool/str for JSON + graph-svc."""
    if value is None:
        return None
    if field in ("dedup_acronym_blocking", "dedup_containment_blocking", "glossary_include_aliases",
                 "glossary_autocheck", "glossary_autopropose"):
        return bool(value)
    if field == "min_docs":
        return int(value)
    if field in GRAPH_QUALITY_ENUMS:
        return str(value)
    return float(value)


def resolve_graph_quality_policy(db, workspace=None, repository=None) -> dict:
    """The effective policy for a scope: start from :data:`GRAPH_QUALITY_DEFAULTS`, overlay the workspace
    row's set knobs, then the repository row's set knobs (repo wins). ONE resolver, block-level fallback —
    the same shape as ``resolve_ci_gate_mode`` but for a typed block. Any scope may be omitted.

    ``repository`` may be a Repository (its ``workspace_id`` supplies the workspace layer automatically when
    ``workspace`` isn't passed)."""
    from .repository import Repository  # local import avoids a model import cycle

    ws_id = getattr(workspace, "id", None)
    if ws_id is None and repository is not None:
        ws_id = getattr(repository, "workspace_id", None)
    repo_id = getattr(repository, "id", None)

    policy = dict(GRAPH_QUALITY_DEFAULTS)

    if ws_id is not None:
        ws_cfg = (
            db.query(GraphQualityConfig)
            .filter(GraphQualityConfig.workspace_id == ws_id)
            .first()
        )
        if ws_cfg:
            policy.update(ws_cfg.overrides())

    if repo_id is not None:
        repo_cfg = (
            db.query(GraphQualityConfig)
            .filter(GraphQualityConfig.repository_id == repo_id)
            .first()
        )
        if repo_cfg:
            policy.update(repo_cfg.overrides())

    return policy
