"""Provider-agnostic external-tracker sync engine (atlas #412).

P0 (#413) ships the pure foundation used by every provider:

- ``canonical`` — the atlas-vocabulary lingua franca (``CanonicalIssue`` / ``CanonicalComment``)
  the engine speaks; each provider maps its native payload into/out of it.
- ``provider`` — the ``SyncProvider`` port a connector (Linear in P1, Jira in P5) implements.
- ``mapping`` — pure status/priority/label translation + the ``sync_hash`` echo-suppression
  primitives. No DB, no network — unit-tested in isolation.
"""

from .canonical import CanonicalIssue, CanonicalComment, CanonicalUserRef
from .provider import (
    SyncProvider,
    ExternalProject,
    ExternalState,
    ExternalRef,
    WebhookEvent,
)
from .mapping import (
    FieldMaps,
    field_maps_from,
    map_status_out,
    map_status_in,
    map_priority_out,
    map_priority_in,
    map_labels_out,
    map_labels_in,
    compute_sync_hash,
    compute_comment_hash,
    compute_echo_hash,
    is_echo,
)
# Importing hooks registers the (gated) commit-listener that enqueues outbound sync on any
# Issue/Comment write — active in both the API and the worker whenever this package loads.
from . import hooks  # noqa: F401,E402

__all__ = [
    "CanonicalIssue",
    "CanonicalComment",
    "CanonicalUserRef",
    "SyncProvider",
    "ExternalProject",
    "ExternalState",
    "ExternalRef",
    "WebhookEvent",
    "FieldMaps",
    "field_maps_from",
    "map_status_out",
    "map_status_in",
    "map_priority_out",
    "map_priority_in",
    "map_labels_out",
    "map_labels_in",
    "compute_sync_hash",
    "compute_comment_hash",
    "compute_echo_hash",
    "is_echo",
]
