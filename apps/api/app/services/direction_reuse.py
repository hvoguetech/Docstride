"""Reuse of captured user directions — the second half of the directions feature.

Capture (atlas #174) classified every human ``message`` event as ``kickoff | steer |
interrupt`` on ``agent_trace_events.message_subtype``. This service turns those captured
directions into a REUSABLE signal: the recurring instructions humans keep giving agents
in a repository — so a fresh run can pull "what people here keep asking for" instead of
the human re-typing the same course-correction every session.

Design mirrors :mod:`context_assembly`: deterministic and dependency-free (no LLM, no
embeddings), so it is reproducible, unit-testable, and cheap enough for the request path.
Near-duplicate / semantic clustering is a deliberate follow-up (parallel to the Phase-3
embeddings swap in context_assembly); v1 groups by normalized text only.

Scope is the REPOSITORY: runs carry a denormalized ``repository_id`` (stamped at bind
time), so we mine every captured run that worked this repo. ``steer`` + ``interrupt`` are
the reusable *corrective* signal by default — a bare ESC interrupt is just the marker and
drops out under the length floor, while an interrupt that carries a real instruction keeps
it (the marker prefix is stripped). ``kickoff`` prompts are task-specific openers, included
only when the caller asks for them.
"""

import re
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, AgentTraceEvent, MESSAGE_SUBTYPES
from .transcript_parser import INTERRUPT_MARKER

# The reusable directions are course-corrections + interrupts-with-instructions; the
# opening ask (kickoff) is task-specific, so it is opt-in.
DEFAULT_SUBTYPES = ("steer", "interrupt")

# Normalized directions shorter than this are dropped as noise (bare interrupt markers,
# "ok", "go", "yes"). Kept small so real short directions ("use uv") still survive.
MIN_DIRECTION_CHARS = 4

# Safety valve: cap the number of (most-recent-first) events scanned before we group, and
# report when the cap actually bit. Prevents an unbounded scan of a very long history.
MAX_SCAN = 5000


def _strip_interrupt_marker(text: str) -> str:
    """Drop a leading ``[Request interrupted by user…]`` marker, keeping any real
    instruction that follows it on the same event.

    Claude Code writes the ESC marker as its own user message; when the human stops a turn
    *and* redirects in one go, the redirection can ride along after the marker. We keep the
    redirection and discard the marker so it doesn't pollute the grouping key."""
    stripped = text.lstrip()
    if not stripped.startswith(INTERRUPT_MARKER):
        return text
    close = stripped.find("]")
    if close == -1:  # malformed marker with no closing bracket — treat the whole line as marker
        return ""
    return stripped[close + 1:].strip()


_WS = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """Grouping key: marker-stripped, lower-cased, whitespace-collapsed, trimmed."""
    return _WS.sub(" ", _strip_interrupt_marker(text or "").lower()).strip()


def _display(text: str) -> str:
    """Human-facing representative text: marker stripped, whitespace collapsed, case kept."""
    return _WS.sub(" ", _strip_interrupt_marker(text or "")).strip()


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def recurring_directions(
    db: Session,
    repository_id,
    *,
    subtypes: Optional[Sequence[str]] = None,
    min_occurrences: int = 1,
    limit: int = 50,
    since_days: Optional[int] = None,
    now: Optional[datetime] = None,
    max_scan: int = MAX_SCAN,
) -> Dict:
    """Mine a repository's captured directions into a ranked, deduped, reusable set.

    Returns the directions humans have repeatedly given agents working this repo, ranked by
    how many distinct runs repeated each one (the reuse signal), then total occurrences,
    then recency. ``min_occurrences`` filters on total occurrences (``1`` returns every
    captured direction — a recent-directions digest; ``2+`` keeps only the recurring ones).

    ``subtypes`` defaults to ``steer + interrupt``; pass ``["kickoff"]`` (or include it) to
    fold in opening asks. Unknown subtypes are rejected. ``since_days`` restricts to
    directions captured in the trailing window.
    """
    now = now or datetime.now(timezone.utc)

    requested = list(subtypes) if subtypes else list(DEFAULT_SUBTYPES)
    valid = [s for s in requested if s in MESSAGE_SUBTYPES]
    if not valid:
        raise ValueError(
            f"subtypes must be a non-empty subset of {MESSAGE_SUBTYPES}; got {requested!r}"
        )

    if min_occurrences < 1:
        min_occurrences = 1

    # Candidate events: human directions on runs bound to this repo, of the requested
    # subtypes, within the optional recency window. Ordered most-recent-first with a stable
    # id tie-break so selection under the scan cap is reproducible.
    q = (
        db.query(AgentTraceEvent)
        .join(AgentRun, AgentTraceEvent.run_id == AgentRun.id)
        .filter(
            AgentRun.repository_id == repository_id,
            AgentTraceEvent.type == "message",
            AgentTraceEvent.role == "user",
            AgentTraceEvent.message_subtype.in_(valid),
        )
    )
    if since_days is not None:
        q = q.filter(AgentTraceEvent.created_at >= now - timedelta(days=since_days))

    candidates_total = q.count()
    events = (
        q.order_by(AgentTraceEvent.created_at.desc(), AgentTraceEvent.id.desc())
        .limit(max_scan)
        .all()
    )
    candidates_truncated = candidates_total > max_scan

    # Group by normalized text. We scan most-recent-first, so the FIRST event seen for a
    # group is its latest occurrence (→ representative text + last_seen); the LAST is the
    # oldest (→ first_seen). Insertion order (OrderedDict) also preserves recency for a
    # stable pre-sort.
    groups: "OrderedDict[str, dict]" = OrderedDict()
    for e in events:
        raw = e.preview or ""
        key = _normalize(raw)
        if len(key) < MIN_DIRECTION_CHARS:
            continue
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "text": _display(raw),          # latest verbatim (marker-stripped)
                "occurrences": 0,
                "run_ids": set(),
                "example_run_ids": [],           # up to 3, most-recent-first
                "subtypes": set(),
                "last_seen": e.created_at,       # first seen in desc scan = latest
                "first_seen": e.created_at,
            }
        g["occurrences"] += 1
        g["subtypes"].add(e.message_subtype)
        g["first_seen"] = e.created_at           # keeps overwriting → ends at the oldest
        rid = str(e.run_id)
        if rid not in g["run_ids"]:
            g["run_ids"].add(rid)
            if len(g["example_run_ids"]) < 3:
                g["example_run_ids"].append(rid)

    directions = [
        {
            "text": g["text"],
            "occurrences": g["occurrences"],
            "distinct_runs": len(g["run_ids"]),
            "subtypes": sorted(g["subtypes"]),
            "first_seen": _iso(g["first_seen"]),
            "last_seen": _iso(g["last_seen"]),
            "example_run_ids": g["example_run_ids"],
        }
        for g in groups.values()
        if g["occurrences"] >= min_occurrences
    ]

    # Rank: repeated across the most sessions first (the reuse signal), then total
    # occurrences, then recency; normalized-key alpha as the final deterministic tie-break.
    directions.sort(
        key=lambda d: (d["distinct_runs"], d["occurrences"], d["last_seen"] or "", d["text"].lower()),
        reverse=True,
    )

    return {
        "repository_id": str(repository_id),
        "subtypes": valid,
        "since_days": since_days,
        "min_occurrences": min_occurrences,
        "scanned": len(events),
        "candidates_total": candidates_total,
        "candidates_truncated": candidates_truncated,
        "directions": directions[:limit],
        "total": min(len(directions), limit),
    }
