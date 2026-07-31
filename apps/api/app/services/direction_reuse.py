"""Reuse of captured user directions — the second half of the directions feature.

Capture (atlas #174) classified every human ``message`` event as ``kickoff | steer |
interrupt`` on ``agent_trace_events.message_subtype``. This service turns those captured
directions into a REUSABLE signal: the recurring instructions humans keep giving agents
in a repository — so a fresh run can pull "what people here keep asking for" instead of
the human re-typing the same course-correction every session.

Design mirrors :mod:`context_assembly`: deterministic and dependency-free (no LLM, no
embeddings), so it is reproducible, unit-testable, and cheap enough for the request path.
Captured events are first filtered of chatter — approvals ("yes commit it", "continue") and
harness/system messages (``<task-notification>`` …) that carry no reusable instruction
(``filter_noise=True``) — then grouped by normalized text, then near-duplicate phrasings are
merged by deterministic token similarity (``cluster=True``). A semantic "is this a standing
rule?" pass remains a later step, parallel to the Phase-3 embeddings swap in context_assembly.

Scope is the REPOSITORY: runs carry a denormalized ``repository_id`` (stamped at bind
time), so we mine every captured run that worked this repo. ``steer`` + ``interrupt`` are
the reusable *corrective* signal by default — a bare ESC interrupt is just the marker and
drops out under the length floor, while an interrupt that carries a real instruction keeps
it (the marker prefix is stripped). ``kickoff`` prompts are task-specific openers, included
only when the caller asks for them.
"""

import html as _html
import re
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, AgentTraceEvent, MESSAGE_SUBTYPES
from .transcript_parser import INTERRUPT_MARKER

# Longest title we auto-derive from a promoted direction's text.
_TITLE_MAX = 72

# The reusable directions are course-corrections + interrupts-with-instructions; the
# opening ask (kickoff) is task-specific, so it is opt-in.
DEFAULT_SUBTYPES = ("steer", "interrupt")

# Normalized directions shorter than this are dropped as noise (bare interrupt markers,
# "ok", "go", "yes"). Kept small so real short directions ("use uv") still survive.
MIN_DIRECTION_CHARS = 4

# Safety valve: cap the number of (most-recent-first) events scanned before we group, and
# report when the cap actually bit. Prevents an unbounded scan of a very long history.
MAX_SCAN = 5000

# Near-duplicate clustering: two exact-normalized groups merge when their significant-token
# sets overlap at least this much (Jaccard). Deterministic, no embeddings — the semantic/
# embedding swap remains a later step (parallel to context_assembly Phase 3).
SIM_THRESHOLD = 0.6

# Dropped before similarity so phrasing filler ("run THE tests" vs "run tests PLEASE")
# doesn't block a merge. Deliberately tiny — real direction verbs ("use", "add", "run")
# must survive, so this is filler/politeness only, not a general stopword list.
_STOPWORDS = frozenset(
    {"the", "a", "an", "and", "or", "to", "of", "for", "please", "just",
     "actually", "also", "too", "then", "now", "it", "this", "that"}
)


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

# Leading attachment marker Claude Code injects before the human's real text.
_IMAGE_MARKER = re.compile(r"^\s*\[Image #\d+\]\s*")


def _strip_markers(text: str) -> str:
    """Strip leading harness markers ([Image #N], [Request interrupted…]) that precede the
    human's real text, keeping whatever instruction follows. Repeats so stacked markers
    ("[Image #1] [Request interrupted…] revert that") fully unwrap."""
    cur, prev = (text or ""), None
    while cur != prev:
        prev = cur
        cur = _strip_interrupt_marker(_IMAGE_MARKER.sub("", cur))
    return cur


def _normalize(text: str) -> str:
    """Grouping key: marker-stripped, lower-cased, whitespace-collapsed, trimmed."""
    return _WS.sub(" ", _strip_markers(text).lower()).strip()


def _display(text: str) -> str:
    """Human-facing representative text: marker stripped, whitespace collapsed, case kept."""
    return _WS.sub(" ", _strip_markers(text)).strip()


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _sig_tokens(norm_key: str) -> frozenset:
    """Significant tokens of a normalized direction, for near-duplicate matching."""
    return frozenset(
        t for t in re.findall(r"[a-z0-9]+", norm_key)
        if len(t) > 2 and t not in _STOPWORDS
    )


def _similar(a: frozenset, b: frozenset) -> bool:
    """True if two significant-token sets are near-duplicates (Jaccard ≥ threshold).

    Single-token directions ("use uv") must match EXACTLY — one shared token out of a
    two-token union would otherwise over-merge unrelated short commands."""
    if not a or not b:
        return a == b
    if len(a) == 1 or len(b) == 1:
        return a == b
    return len(a & b) / len(a | b) >= SIM_THRESHOLD


# ── noise / approval filtering ────────────────────────────────────────────────
# A production audit showed the raw capture is dominated by conversational chatter —
# approvals ("yes do that", "ok commit", "continue") and harness-injected system messages
# (<task-notification>…) — NOT reusable guidance. Recurrence-ranking then surfaces the
# LEAST useful items first. This deterministic filter drops that chatter so what remains is
# actual instruction content. (A semantic "is this a standing rule?" pass is the next step.)

# Harness/system messages that arrive as user-role events but are not human directions.
_NOISE_SUBSTRINGS = (
    "<task-notification", "<tool-use-id", "<task-id", "<output-file",
    "<local-command", "<system-reminder", "<command-name", "<command-message",
)

# Pure approvals / acknowledgements / politeness + bare ops-approval verbs. A direction that
# reduces to NOTHING BUT these carries no reusable instruction ("yes commit it", "ok do it",
# "continue"). Real directions keep a content word that survives the cut ("run the TESTS",
# "use UV", "add to GITIGNORE"), so this removes only the chatter, not the guidance.
_FILLER = frozenset({
    "yes", "yeah", "yep", "yup", "ya", "ok", "okay", "kk", "sure", "cool", "nice", "great",
    "good", "fine", "perfect", "awesome", "thanks", "thx", "lgtm", "proceed", "continue",
    "go", "ahead", "do", "done", "it", "that", "this", "these", "those", "both", "now",
    "then", "so", "lets", "let", "us", "we", "will", "can", "could", "should", "would",
    "just", "also", "and", "or", "to", "the", "a", "an", "with", "for", "on", "in", "of",
    "please", "pls", "first", "next", "too", "yok",  # 'yok' = observed typo of 'ok'
    # bare ops-approval verbs: reusable only WITH an object, which itself survives the cut
    "commit", "push", "deploy", "merge", "ship", "try", "run", "build", "file", "fix",
    "check", "add", "make", "start", "create", "update",
})


def _has_content(normalized_key: str) -> bool:
    """True if the direction has at least one substantive (>2-char, non-filler) token."""
    return any(
        len(t) > 2 and t not in _FILLER
        for t in re.findall(r"[a-z0-9]+", normalized_key)
    )


def _is_noise(raw: str, normalized_key: str) -> bool:
    """A captured message that is NOT a reusable direction: harness/system chatter, or a bare
    approval/acknowledgement with no instruction content."""
    low = raw.lower()
    if any(m in low for m in _NOISE_SUBSTRINGS):
        return True
    return not _has_content(normalized_key)


def recurring_directions(
    db: Session,
    repository_id,
    *,
    subtypes: Optional[Sequence[str]] = None,
    min_occurrences: int = 1,
    limit: int = 50,
    since_days: Optional[int] = None,
    cluster: bool = True,
    filter_noise: bool = True,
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

    ``cluster`` (default on) additionally merges near-duplicate phrasings ("run the tests"
    / "run tests please") via deterministic token similarity, so occurrences aren't split
    across wordings; set it False for raw exact-text grouping.

    ``filter_noise`` (default on) drops conversational chatter — approvals ("yes commit it",
    "ok do it", "continue") and harness/system messages (``<task-notification>`` …) — that
    are captured as user events but carry no reusable instruction; set False to see raw
    capture. ``filtered_noise`` in the result reports how many were dropped.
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
    filtered_noise = 0
    for e in events:
        raw = e.preview or ""
        key = _normalize(raw)
        if len(key) < MIN_DIRECTION_CHARS:
            continue
        if filter_noise and _is_noise(raw, key):
            filtered_noise += 1
            continue
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "key": key,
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

    final_groups = _cluster(list(groups.values())) if cluster else list(groups.values())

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
        for g in final_groups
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
        "clustered": cluster,
        "filtered_noise": filtered_noise,
        "scanned": len(events),
        "candidates_total": candidates_total,
        "candidates_truncated": candidates_truncated,
        "directions": directions[:limit],
        "total": min(len(directions), limit),
    }


def _cluster(groups: List[dict]) -> List[dict]:
    """Merge near-duplicate exact-text groups into one direction each.

    Anchor-based (star) clustering, not single-link: groups are visited most-recent-first
    (so the anchor — and thus the representative text — is the latest phrasing) and each
    later group is compared to the ANCHOR only, so a cluster can't chain across dissimilar
    members. Fully deterministic: the visit order tie-breaks on occurrences then key."""
    ordered = sorted(
        groups, key=lambda g: (g["last_seen"], g["occurrences"], g["key"]), reverse=True
    )
    sigs = [_sig_tokens(g["key"]) for g in ordered]
    used = [False] * len(ordered)
    merged: List[dict] = []

    for i, anchor in enumerate(ordered):
        if used[i]:
            continue
        used[i] = True
        for j in range(i + 1, len(ordered)):
            if used[j] or not _similar(sigs[i], sigs[j]):
                continue
            used[j] = True
            other = ordered[j]
            anchor["occurrences"] += other["occurrences"]
            anchor["subtypes"] |= other["subtypes"]
            anchor["first_seen"] = min(anchor["first_seen"], other["first_seen"])
            anchor["last_seen"] = max(anchor["last_seen"], other["last_seen"])
            for rid in other["run_ids"]:
                if rid not in anchor["run_ids"]:
                    anchor["run_ids"].add(rid)
                    if len(anchor["example_run_ids"]) < 3:
                        anchor["example_run_ids"].append(rid)
        merged.append(anchor)
    return merged


# ── promotion: a recurring direction → durable-knowledge context unit ──────────


def _default_title(text: str) -> str:
    """Derive a stable, human-readable title from a direction's text."""
    one_line = _WS.sub(" ", text).strip()
    if len(one_line) > _TITLE_MAX:
        one_line = one_line[: _TITLE_MAX - 1].rstrip() + "…"
    return f"Direction: {one_line}"


def _guidance_body(text: str) -> Tuple[str, str, dict]:
    """Render a promoted direction as (content_text, content_html, content_json/tiptap).

    The direction text is carried verbatim in the body so retrieval relevance
    (term-overlap in context_assembly) matches the same words the human keeps using."""
    lead = (
        "Standing direction — promoted from a recurring instruction captured in this "
        "project's agent run telemetry. Apply it by default when working here."
    )
    content_text = f"{lead}\n\n> {text}"
    content_html = f"<p>{_html.escape(lead)}</p><blockquote><p>{_html.escape(text)}</p></blockquote>"
    content_json = {
        "type": "doc",
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": lead}]},
            {
                "type": "blockquote",
                "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
            },
        ],
    }
    return content_text, content_html, content_json


def promote_direction(
    db: Session,
    repository,
    author,
    *,
    text: str,
    title: Optional[str] = None,
    scope: str = "repo",
) -> Tuple[object, bool]:
    """Promote a captured direction into a durable-knowledge context unit so it flows through
    ``assemble_context`` for future runs. Returns ``(document, created)``.

    Idempotent by title: re-promoting the same direction appends a revision to the existing
    active unit instead of duplicating it.

    Accountability: creating a context unit is EXECUTION work — agents MAY do it, exactly as
    with ``create_document`` — and ``authored_by_type`` records who promoted it. A HUMAN
    elevates it to the top retrieval-authority tier through the existing ``verify_document``
    flow; that human attestation is the ratification, not a gate on creation.
    """
    # Imported here (not at module top) to keep the pure mining path free of the doc layer.
    from ..models.document import Document, DocumentRevision, ContextType, ContextStatus
    from . import chunking, activity_log

    text = _WS.sub(" ", (text or "")).strip()
    if not text:
        raise ValueError("text is required to promote a direction")

    title = (title or _default_title(text)).strip()

    workspace_id = None
    if scope == "workspace":
        if not repository.workspace_id:
            raise ValueError("repository is not in a workspace; cannot promote workspace-scoped")
        workspace_id = repository.workspace_id
    elif scope != "repo":
        raise ValueError("scope must be 'repo' or 'workspace'")

    content_text, content_html, content_json = _guidance_body(text)
    author_type = getattr(author, "user_type", "human") or "human"

    # Idempotent by (repo, title, top-level): re-promoting updates rather than duplicates.
    existing = (
        db.query(Document)
        .filter(
            Document.repository_id == repository.id,
            Document.title == title,
            Document.context_status == ContextStatus.active,
            Document.folder_id.is_(None),
        )
        .first()
    )
    if existing is not None:
        if existing.is_locked:
            raise ValueError(
                f"a document named '{title}' is checked out; promote after it is unlocked"
            )
        max_rev = (
            db.query(func.max(DocumentRevision.revision_number))
            .filter(DocumentRevision.document_id == existing.id)
            .scalar()
        ) or 0
        rev = DocumentRevision(
            document_id=existing.id, revision_number=max_rev + 1, editor_id=author.id,
            title=title, content_json=content_json, content_html=content_html,
            content_text=content_text, summary="Re-promoted recurring direction (telemetry)",
        )
        db.add(rev)
        db.flush()
        existing.current_revision_id = rev.id
        chunking.reindex_document(db, existing)
        activity_log.record_event(
            db, "document_revised", repository_id=repository.id,
            actor=author.username, actor_id=author.id, new_value=title,
            comment="promoted recurring direction → new revision",
        )
        db.commit()
        db.refresh(existing)
        return existing, False

    document = Document(
        repository_id=repository.id, workspace_id=workspace_id, title=title,
        author_id=author.id, context_type=ContextType.durable_knowledge,
        context_status=ContextStatus.active, authored_by_type=author_type,
    )
    db.add(document)
    db.flush()

    try:  # FGA placement: author + repository. No-op while off.
        from ..rbac import fga
        fga.set_document_placement(document.id, author.username, repo_id=repository.id)
    except Exception:
        pass

    rev = DocumentRevision(
        document_id=document.id, revision_number=1, editor_id=author.id, title=title,
        content_json=content_json, content_html=content_html, content_text=content_text,
        summary="Promoted from a recurring agent direction (telemetry)",
    )
    db.add(rev)
    db.flush()
    document.current_revision_id = rev.id
    chunking.reindex_document(db, document)
    activity_log.record_event(
        db, "document_created", repository_id=repository.id,
        actor=author.username, actor_id=author.id, new_value=title,
        comment="promoted recurring direction → durable_knowledge",
    )
    db.commit()
    db.refresh(document)
    return document, True
