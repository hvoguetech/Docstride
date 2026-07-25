"""The atlas-vocabulary canonical representation the sync engine speaks.

Everything the engine reasons about is expressed in ATLAS terms — ``status`` is one of
``ISSUE_STATUSES``, ``priority`` one of the atlas priorities, ``labels`` are atlas label
names, ``assignees`` are identified by email (the stable cross-system key; atlas has no
per-provider account-id column). A provider converts its native payload into a
``CanonicalIssue`` on the way in and back out on the way out, using the maps in
``mapping.py``. Because both the outbound (from the atlas ``Issue``) and inbound (from an
external webhook) paths land on the SAME canonical shape, a single ``compute_sync_hash``
over it is directly comparable on both sides — which is what makes echo suppression work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class CanonicalUserRef:
    """A person, identified by the cross-system stable key (email).

    ``external_id`` / ``display_name`` are opportunistic hints a provider may fill; only
    ``email`` participates in the sync hash and in assignee matching.
    """
    email: Optional[str] = None
    external_id: Optional[str] = None
    display_name: Optional[str] = None


@dataclass
class CanonicalComment:
    """A comment in atlas vocabulary."""
    body: str = ""
    author: Optional[CanonicalUserRef] = None
    external_id: Optional[str] = None
    external_url: Optional[str] = None


@dataclass
class CanonicalIssue:
    """An issue in atlas vocabulary — the engine's lingua franca.

    ``status`` uses the atlas board axis (ISSUE_STATUSES: open/in_progress/dev_done/
    closed/blocked); ``priority`` the atlas priorities (low/normal/high/critical);
    ``type`` one of ISSUE_TYPES. ``assignees`` and ``labels`` are order-insensitive sets
    (the hash normalizes them). The ``external_*`` fields carry provider identity when the
    canonical issue was produced FROM an external payload; they're empty on the outbound
    path (the atlas issue doesn't know them until the link row is written).
    """
    title: str = ""
    body: str = ""
    status: str = "open"
    priority: str = "normal"
    type: str = "task"
    assignees: list[CanonicalUserRef] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    external_id: Optional[str] = None
    external_key: Optional[str] = None
    external_url: Optional[str] = None
