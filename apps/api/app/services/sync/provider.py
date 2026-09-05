"""The ``SyncProvider`` port every external-tracker connector implements.

A provider owns exactly two things: external network I/O and the native↔canonical field
translation (which it does via ``mapping.py`` + the per-repo ``FieldMaps``). The engine
(P2/P3) is provider-agnostic — it calls these methods and never touches a Linear/Jira SDK
directly. ``LinearProvider`` lands in P1/P2, ``JiraProvider`` in P5; both satisfy this ABC,
which is why the engine can treat them identically.

The connection object (``conn``) is provider-specific (e.g. a decrypted-token holder for
Linear); it is typed ``object`` here so this module stays import-light and provider-free.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from .canonical import CanonicalIssue, CanonicalComment
from .mapping import FieldMaps


@dataclass(frozen=True)
class ExternalProject:
    """A project/team on the external side that a Repository can bind to."""
    id: str
    name: str
    key: Optional[str] = None


@dataclass(frozen=True)
class ExternalState:
    """A workflow state offered by the external project (for building ``status_map``)."""
    id: str
    name: str
    type: Optional[str] = None   # provider category hint, e.g. backlog/started/completed


@dataclass(frozen=True)
class ExternalRef:
    """What an external create/update returns — enough to write an ``IssueSyncLink``."""
    external_id: str
    external_key: Optional[str] = None
    external_url: Optional[str] = None


@dataclass
class WebhookEvent:
    """A normalized inbound event the engine can act on without provider knowledge."""
    action: str                       # created | updated | removed
    entity_type: str                  # issue | comment
    external_id: str
    canonical_issue: Optional[CanonicalIssue] = None
    canonical_comment: Optional[CanonicalComment] = None
    external_issue_id: Optional[str] = None   # parent issue for a comment event
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class WebhookRouting:
    """The identity the engine needs to route an inbound payload to the right workspace +
    project mapping BEFORE it can build ``FieldMaps`` and fully parse the event.

    Extracted from the raw payload without any per-repo maps (there's a chicken-and-egg:
    you need the mapping to reverse-map status, but you need these ids to FIND the mapping).
    ``org_id`` → the ``WorkspaceLinearConnection`` (workspace); ``external_project_id`` →
    the ``ProjectSyncMapping`` (repo + field maps)."""
    org_id: Optional[str] = None
    external_project_id: Optional[str] = None
    external_id: Optional[str] = None
    entity_type: str = "issue"          # SYNC_ENTITY_TYPES
    action: str = "updated"             # created | updated | removed


class SyncProvider(ABC):
    """Contract for a two-way external-tracker connector."""

    #: stable key, one of models.SYNC_PROVIDERS ("linear" | "jira")
    provider_key: str = ""

    # ── discovery (drives the mapping UI) ──────────────────────────────────────
    @abstractmethod
    def list_projects(self, conn: object) -> list[ExternalProject]:
        """List projects/teams the connection can see."""

    @abstractmethod
    def list_states(self, conn: object, external_project_id: str) -> list[ExternalState]:
        """List the workflow states of one external project."""

    # ── reads ──────────────────────────────────────────────────────────────────
    @abstractmethod
    def fetch_issue(self, conn: object, maps: FieldMaps, external_id: str) -> CanonicalIssue:
        """Fetch one external issue and map it to canonical (atlas vocab)."""

    # ── writes (outbound: atlas → external) ─────────────────────────────────────
    @abstractmethod
    def create_issue(self, conn: object, maps: FieldMaps,
                     external_project_id: str, issue: CanonicalIssue) -> ExternalRef:
        """Create the external issue for a new atlas issue."""

    @abstractmethod
    def update_issue(self, conn: object, maps: FieldMaps,
                     external_id: str, issue: CanonicalIssue) -> ExternalRef:
        """Update an existing external issue to match the canonical issue."""

    @abstractmethod
    def create_comment(self, conn: object, external_issue_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        """Post a new comment on the external issue."""

    @abstractmethod
    def update_comment(self, conn: object, external_comment_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        """Update an existing external comment."""

    # ── inbound (external → atlas) ──────────────────────────────────────────────
    @abstractmethod
    def verify_webhook(self, headers: dict, raw_body: bytes, secret: str) -> bool:
        """Verify the inbound webhook signature (HMAC) before trusting the payload."""

    @abstractmethod
    def parse_webhook(self, maps: FieldMaps, payload: dict) -> Optional[WebhookEvent]:
        """Normalize a verified webhook payload into a ``WebhookEvent`` (or None to ignore)."""

    # ── concrete helpers (default no-op so existing/foundation providers keep working;
    #    a real connector overrides the ones it needs) ─────────────────────────────────
    def route_webhook(self, payload: dict) -> Optional["WebhookRouting"]:
        """Map-free extraction of routing identity from a raw payload. The engine calls this
        first (to find the workspace + mapping), then calls ``parse_webhook`` with the maps.
        Default returns ``None`` (unroutable)."""
        return None

    def validate_connection(self, conn: object) -> tuple[Optional[str], Optional[str]]:
        """Probe the connection and return ``(external_org_id, external_org_name)`` — used by
        the connect endpoint to confirm a token works and capture the org. Default: no-op."""
        return (None, None)
