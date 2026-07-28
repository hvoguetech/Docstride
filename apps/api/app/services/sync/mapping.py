"""Pure field translation + echo-suppression primitives. No DB, no network.

The per-repo maps (``ProjectSyncMapping.status_map`` / ``priority_map`` / ``label_map``)
are stored ATLAS-keyed (``{atlas_value: external_value}``). Outbound uses them directly;
inbound uses the derived reverse. ``FieldMaps`` caches both directions so the engine
doesn't rebuild the reverse per call.

Reverse-map caveat: if two atlas values map to the SAME external value the reverse can't
be bijective — we keep the first atlas value in sorted order (deterministic) and note it.
Callers that need a guaranteed round-trip (e.g. the P0 tests) use bijective maps.

``compute_sync_hash`` is the echo guard: it hashes the ATLAS-vocabulary content snapshot,
so the value computed when we PUSH (from the atlas issue) equals the value computed when
the same write ECHOES back through a webhook (mapped external→canonical). Equal hash ⇒ our
own write bouncing back ⇒ drop it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Optional

from .canonical import CanonicalComment, CanonicalIssue

# Fields that participate in issue content sync (and therefore in the hash). Order here is
# irrelevant — the hash sorts keys — but this is the authoritative list of "synced" fields.
SYNCED_ISSUE_FIELDS = ("title", "body", "status", "priority", "type", "assignees", "labels")


def _reverse(m: Optional[dict]) -> dict:
    """Derive {external: atlas} from an atlas-keyed map, first-in-sorted-order wins."""
    out: dict = {}
    for atlas_val in sorted((m or {}).keys()):
        ext_val = m[atlas_val]
        out.setdefault(ext_val, atlas_val)
    return out


@dataclass
class FieldMaps:
    """Both directions of the per-repo status/priority/label maps, precomputed."""
    status_out: dict = field(default_factory=dict)      # atlas_status -> external_state
    priority_out: dict = field(default_factory=dict)    # atlas_priority -> external_priority
    label_out: dict = field(default_factory=dict)       # atlas_label -> external_label
    status_in: dict = field(default_factory=dict)       # external_state -> atlas_status
    priority_in: dict = field(default_factory=dict)
    label_in: dict = field(default_factory=dict)


def field_maps_from(mapping: Optional[object]) -> FieldMaps:
    """Build ``FieldMaps`` from a ``ProjectSyncMapping`` row (or any object exposing the
    ``status_map`` / ``priority_map`` / ``label_map`` attrs). ``None`` → empty maps."""
    status_map = getattr(mapping, "status_map", None) or {}
    priority_map = getattr(mapping, "priority_map", None) or {}
    label_map = getattr(mapping, "label_map", None) or {}
    return FieldMaps(
        status_out=dict(status_map),
        priority_out=dict(priority_map),
        label_out=dict(label_map),
        status_in=_reverse(status_map),
        priority_in=_reverse(priority_map),
        label_in=_reverse(label_map),
    )


# ── status / priority: explicit maps, no identity fallback (workflow vocabularies
#    differ between systems, so an unmapped value returns None and the caller decides
#    whether to skip the field). ────────────────────────────────────────────────────
def map_status_out(atlas_status: str, maps: FieldMaps) -> Optional[str]:
    return maps.status_out.get(atlas_status)


def map_status_in(external_state: str, maps: FieldMaps) -> Optional[str]:
    return maps.status_in.get(external_state)


def map_priority_out(atlas_priority: str, maps: FieldMaps) -> Optional[str]:
    return maps.priority_out.get(atlas_priority)


def map_priority_in(external_priority: str, maps: FieldMaps) -> Optional[str]:
    return maps.priority_in.get(external_priority)


# ── labels: identity fallback (labels↔tags match by name by default; the map only
#    overrides the exceptions). ───────────────────────────────────────────────────────
def map_labels_out(atlas_labels: list[str], maps: FieldMaps) -> list[str]:
    return [maps.label_out.get(name, name) for name in atlas_labels]


def map_labels_in(external_labels: list[str], maps: FieldMaps) -> list[str]:
    return [maps.label_in.get(name, name) for name in external_labels]


# ── echo-suppression hashing ─────────────────────────────────────────────────────────
def _issue_snapshot(issue: CanonicalIssue) -> dict:
    """Order-insensitive content snapshot used for the hash (atlas vocabulary only)."""
    emails = sorted(
        a.email.strip().lower() for a in issue.assignees if a and a.email
    )
    return {
        "title": issue.title or "",
        "body": issue.body or "",
        "status": issue.status or "",
        "priority": issue.priority or "",
        "type": issue.type or "",
        "assignees": emails,
        "labels": sorted(issue.labels or []),
    }


def _digest(snapshot: dict) -> str:
    blob = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def compute_sync_hash(issue: CanonicalIssue) -> str:
    """Stable sha256 of the canonical issue's synced content. Deterministic and
    order-insensitive over assignees/labels."""
    return _digest(_issue_snapshot(issue))


def compute_comment_hash(comment: CanonicalComment) -> str:
    """Stable sha256 of a canonical comment's synced content (body + author email)."""
    author = comment.author.email.strip().lower() if comment.author and comment.author.email else ""
    return _digest({"body": comment.body or "", "author": author})


# Fields that round-trip faithfully atlas↔provider — the ONLY fields safe to use for inbound
# echo detection. ``type`` (Linear has none), multi-assignee, and dropped labels do NOT
# round-trip, so they're excluded here (they still ride the full sync_hash outbound).
ECHO_ISSUE_FIELDS = ("title", "body", "status")


def compute_echo_hash(issue: CanonicalIssue) -> str:
    """Narrow hash over round-trippable core fields — used to recognize an inbound echo."""
    return _digest({"title": issue.title or "", "body": issue.body or "",
                    "status": issue.status or ""})


def is_echo(issue: CanonicalIssue, stored_hash: Optional[str]) -> bool:
    """True when an inbound canonical issue matches a stored FULL content hash. (Inbound
    echo suppression in the engine uses ``compute_echo_hash`` — the narrow core hash — since
    the full hash can't be reproduced from the provider side.)"""
    return bool(stored_hash) and compute_sync_hash(issue) == stored_hash
