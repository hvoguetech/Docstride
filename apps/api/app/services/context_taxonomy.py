"""Context supply chain — taxonomy lifecycle rules (Phase 0).

Central place for per-context-type semantics so the API, retrieval (Phase 1),
and the write path (Phase 2) all agree on:
  - which types are included in default retrieval (transcripts are exhaust),
  - default TTL per type (working_state goes stale),
  - which types are append-only (decisions are superseded, never edited in place).
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from ..models.document import ContextType

# Types included in default context retrieval. Transcripts are raw exhaust —
# cheap to store, rarely read, and excluded unless explicitly requested.
DEFAULT_RETRIEVAL_TYPES = {
    ContextType.durable_knowledge,
    ContextType.decision,
    ContextType.working_state,
}

# Default time-to-live per type (None = never expires).
DEFAULT_TTL = {
    ContextType.working_state: timedelta(days=7),
}

# Append-only types: content should not be edited in place, only superseded by a
# newer unit, so the decision record stays immutable and auditable.
APPEND_ONLY_TYPES = {ContextType.decision}


def coerce_type(value) -> ContextType:
    """Normalize a string/enum into a ContextType, raising ValueError if invalid."""
    if isinstance(value, ContextType):
        return value
    try:
        return ContextType(value)
    except (ValueError, KeyError):
        valid = [t.value for t in ContextType]
        raise ValueError(f"Invalid context_type '{value}'. Must be one of: {valid}")


def default_expiry(context_type: ContextType, now: Optional[datetime] = None) -> Optional[datetime]:
    """Return the default expiry timestamp for a type, or None if it never expires."""
    ttl = DEFAULT_TTL.get(context_type)
    if ttl is None:
        return None
    now = now or datetime.now(timezone.utc)
    return now + ttl


def is_append_only(context_type: ContextType) -> bool:
    return context_type in APPEND_ONLY_TYPES


def in_default_retrieval(context_type: ContextType) -> bool:
    return context_type in DEFAULT_RETRIEVAL_TYPES
