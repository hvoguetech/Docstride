"""Architecture artifact — schema + deterministic structural validator (Phase 0).

An architecture artifact is a partly-structured description of the SYSTEM SHAPE
(components, connections, queues, caches, datastores, NFRs, ADRs, open questions).
See docs/architecture-artifact-plan.md §3.

Unlike spec_structure (which asks an LLM to map prose onto a rubric), this is a
PURE, DETERMINISTIC validator over the JSON: reference integrity, per-queue
producer/consumer completeness, required fields, and known enum values. No LLM,
no DB, no I/O — so it is trivially testable and reusable by the doc-type gate
(Phase 1), the Architect agent (Phase 3), and constraint injection (Phase 4).

Palette-binding (validating provider/service values against the workspace Tech
Stack Profile) is deliberately deferred to Phase 2.

Design contract: `validate()` NEVER raises. Malformed input becomes issues, not
exceptions — fail-open, like the rest of the advisory pipeline.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ── Schema vocabulary (docs §3) ──────────────────────────────────────────────

# The eight top-level entity lists that make up an artifact.
ENTITIES: tuple[str, ...] = (
    "components", "connections", "queues", "caches",
    "datastores", "nfrs", "adrs", "open_questions",
)

# Required fields per entity item (non-empty). Everything else is optional.
REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "components": ("id", "name", "responsibility"),
    "connections": ("from", "to", "transport"),
    "queues": ("name", "producer", "consumer"),
    "caches": ("name", "store", "invalidate_on"),
    "datastores": ("name", "owner", "holds"),
    "nfrs": ("metric", "target"),
    "adrs": ("id", "decision", "why", "status"),
    "open_questions": ("q", "status"),
}

# Controlled vocabularies. Unknown values are WARNINGS (the vocab may grow),
# not hard errors — except where a downstream gate depends on them (ADR/question
# status, checked by the Phase 1 gate helper below).
TRANSPORTS = frozenset({"sync_http", "async_queue", "event", "direct_call"})
DELIVERIES = frozenset({"at_most_once", "at_least_once", "exactly_once"})
ADR_STATUSES = frozenset({"proposed", "accepted", "superseded"})
QUESTION_STATUSES = frozenset({"open", "resolved"})

# Fields whose value names a concrete provider service ("prov:Svc") — these are
# palette-bound (docs §6.2): when a resolved Tech Stack Profile palette is supplied,
# a value not in the palette is a WARNING (a gap the Architect should turn into an
# open_question, per Phase 3), not a hard error.
PALETTE_FIELDS = ("store", "engine", "backend", "provider")

EMPTY_ARTIFACT: dict[str, list] = {e: [] for e in ENTITIES}

# Issue severities.
ERROR = "error"      # structural violation → artifact is not well-formed
WARNING = "warning"  # soft signal → still well-formed, worth surfacing


@dataclass
class Issue:
    severity: str            # ERROR | WARNING
    code: str                # stable machine code, e.g. "unknown_reference"
    entity: str              # which entity list, e.g. "connections"
    message: str             # human-readable
    ref: Optional[str] = None  # the offending id/name/index, when identifiable

    def as_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code,
                "entity": self.entity, "message": self.message, "ref": self.ref}


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == WARNING]

    @property
    def ok(self) -> bool:
        """Well-formed = no ERROR issues (warnings are allowed)."""
        return not self.errors

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [i.as_dict() for i in self.issues],
        }


def _nonempty(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, tuple, dict)):
        return len(v) > 0
    return True


def _as_list(artifact: dict, entity: str, out: list[Issue]) -> list:
    """Coerce an entity to a list of dict items; record issues for bad shapes."""
    raw = artifact.get(entity, [])
    if raw is None:
        return []
    if not isinstance(raw, list):
        out.append(Issue(ERROR, "not_a_list", entity, f"'{entity}' must be a list."))
        return []
    items = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            out.append(Issue(ERROR, "not_an_object", entity,
                             f"{entity}[{idx}] must be an object.", ref=str(idx)))
            continue
        items.append(item)
    return items


def validate(artifact: Any, palette: Optional[set[str]] = None) -> ValidationResult:
    """Validate an architecture artifact dict. Never raises.

    Checks (docs §4.2):
      - each entity is a list of objects;
      - required fields present and non-empty per item;
      - reference integrity: connections.from/to reference a declared node
        (component id, or a queue/cache/datastore name); datastores.owner and
        queues.producer/consumer reference an existing component id;
      - every queue has both a producer and a consumer (required-field + ref);
      - duplicate component ids / ADR ids are errors;
      - known enum values for transport/delivery/adr.status/question.status.

    If ``palette`` (a set of "prov:Svc" ids from a resolved Tech Stack Profile) is
    supplied, palette-bound fields (PALETTE_FIELDS) whose value isn't in the palette
    produce an ``off_palette`` WARNING (docs §6.2).
    """
    result = ValidationResult()
    out = result.issues
    try:
        if not isinstance(artifact, dict):
            out.append(Issue(ERROR, "not_an_object", "<root>",
                             "Architecture artifact must be a JSON object."))
            return result

        # Coerce entities.
        parsed = {e: _as_list(artifact, e, out) for e in ENTITIES}

        # Required fields (non-empty).
        for entity, items in parsed.items():
            for idx, item in enumerate(items):
                for f in REQUIRED_FIELDS[entity]:
                    if not _nonempty(item.get(f)):
                        ref = str(item.get("id") or item.get("name") or item.get("metric") or idx)
                        out.append(Issue(ERROR, "missing_field", entity,
                                         f"{entity}[{ref}] is missing required field '{f}'.", ref=ref))

        # Build reference universes.
        component_ids: set[str] = set()
        for idx, c in enumerate(parsed["components"]):
            cid = c.get("id")
            if isinstance(cid, str) and cid:
                if cid in component_ids:
                    out.append(Issue(ERROR, "duplicate_id", "components",
                                     f"Duplicate component id '{cid}'.", ref=cid))
                component_ids.add(cid)

        def _names(entity: str) -> set[str]:
            return {i.get("name") for i in parsed[entity] if isinstance(i.get("name"), str) and i.get("name")}

        node_names = component_ids | _names("queues") | _names("caches") | _names("datastores")

        # Connection reference integrity (endpoints must be declared nodes).
        for idx, conn in enumerate(parsed["connections"]):
            for end in ("from", "to"):
                v = conn.get(end)
                if isinstance(v, str) and v and v not in node_names:
                    out.append(Issue(ERROR, "unknown_reference", "connections",
                                     f"connections[{idx}].{end} '{v}' is not a declared "
                                     f"component/queue/cache/datastore.", ref=v))
            t = conn.get("transport")
            if isinstance(t, str) and t and t not in TRANSPORTS:
                out.append(Issue(WARNING, "unknown_enum", "connections",
                                 f"connections[{idx}].transport '{t}' is not a known transport "
                                 f"({', '.join(sorted(TRANSPORTS))}).", ref=t))

        # Queue producer/consumer must be existing component ids.
        for q in parsed["queues"]:
            name = q.get("name")
            for role in ("producer", "consumer"):
                v = q.get(role)
                if isinstance(v, str) and v and v not in component_ids:
                    out.append(Issue(ERROR, "unknown_reference", "queues",
                                     f"queue '{name}' {role} '{v}' is not an existing component id.",
                                     ref=v))
            d = q.get("delivery")
            if isinstance(d, str) and d and d not in DELIVERIES:
                out.append(Issue(WARNING, "unknown_enum", "queues",
                                 f"queue '{name}' delivery '{d}' is not a known delivery mode.", ref=d))

        # Datastore owner must be an existing component id.
        for ds in parsed["datastores"]:
            owner = ds.get("owner")
            if isinstance(owner, str) and owner and owner not in component_ids:
                out.append(Issue(ERROR, "unknown_reference", "datastores",
                                 f"datastore '{ds.get('name')}' owner '{owner}' is not an existing "
                                 f"component id.", ref=owner))

        # ADR ids unique; statuses known.
        adr_ids: set[str] = set()
        for a in parsed["adrs"]:
            aid = a.get("id")
            if isinstance(aid, str) and aid:
                if aid in adr_ids:
                    out.append(Issue(ERROR, "duplicate_id", "adrs", f"Duplicate ADR id '{aid}'.", ref=aid))
                adr_ids.add(aid)
            st = a.get("status")
            if isinstance(st, str) and st and st not in ADR_STATUSES:
                out.append(Issue(WARNING, "unknown_enum", "adrs",
                                 f"ADR '{aid}' status '{st}' is not a known status.", ref=st))

        for oq in parsed["open_questions"]:
            st = oq.get("status")
            if isinstance(st, str) and st and st not in QUESTION_STATUSES:
                out.append(Issue(WARNING, "unknown_enum", "open_questions",
                                 f"open question status '{st}' is not a known status.", ref=st))

        # Palette binding: service-naming fields must resolve to the Tech Stack Profile.
        if palette is not None:
            for entity, items in parsed.items():
                for item in items:
                    for f in PALETTE_FIELDS:
                        v = item.get(f)
                        if isinstance(v, str) and v and v not in palette:
                            out.append(Issue(WARNING, "off_palette", entity,
                                             f"{entity} {f} '{v}' is not in the workspace "
                                             f"Tech Stack Profile.", ref=v))

    except Exception:  # fail-open: never propagate
        logger.exception("architecture_structure.validate crashed; failing open")
        out.append(Issue(ERROR, "validator_error", "<root>",
                         "Validator encountered an internal error."))
    return result


def gate_blockers(artifact: Any) -> list[str]:
    """Human-readable reasons an artifact cannot yet be approved for release.

    Used by the Phase 1 readiness gate: an architecture may not reach agent_ready
    while any open question is unresolved or any ADR is still merely proposed.
    (This is the DECISION gate; structural well-formedness is `validate().ok`.)
    """
    reasons: list[str] = []
    try:
        if not isinstance(artifact, dict):
            return ["Artifact is not a valid object."]
        open_qs = [q for q in (artifact.get("open_questions") or [])
                   if isinstance(q, dict) and q.get("status") != "resolved"]
        if open_qs:
            reasons.append(f"{len(open_qs)} open question(s) unresolved.")
        proposed = [a for a in (artifact.get("adrs") or [])
                    if isinstance(a, dict) and a.get("status") == "proposed"]
        if proposed:
            reasons.append(f"{len(proposed)} ADR(s) still proposed (not accepted).")
    except Exception:
        logger.exception("architecture_structure.gate_blockers crashed; failing open")
        return []
    return reasons


def entity_counts(artifact: Any) -> dict[str, int]:
    """Convenience summary — count of each entity list (0 for missing/bad)."""
    counts = {}
    for e in ENTITIES:
        v = artifact.get(e) if isinstance(artifact, dict) else None
        counts[e] = len(v) if isinstance(v, list) else 0
    return counts
