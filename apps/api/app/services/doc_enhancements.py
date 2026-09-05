"""Enhancements (change requests) against a document's MASTER copy — detection + merge (atlas #110).

The problem
-----------
A spec already has versions. But "make v7" is the wrong unit for a *proposal*: it loses the fact that
someone asked for a specific change, why, and which part of the document it touches. Teams end up with
a pile of near-identical versions and no single authoritative copy.

The model here
--------------
* The **master copy** is the document itself — ``documents.current_revision_id``. There is exactly one,
  always. It is never forked.
* An **enhancement** is a proposal attached to that master: a title, a rationale, and the markdown it
  wants the master to carry. It lives beside the master until a human accepts or rejects it.
* **Impact detection** answers the question the issue asks — *is this changing an existing portion of the
  document, or adding a new one?* A proposal is split into structural sections (a heading + its body,
  same keying as ``section_merge``) and each is matched against the master:

      ``added``     — that section does not exist in the master yet (purely additive)
      ``modified``  — that section EXISTS and the proposal rewrites it  ← the case that needs review
      ``removed``   — the proposal asks to drop an existing section
      ``unchanged`` — byte-identical to what the master already says (a no-op)

  An enhancement whose entries are all ``added`` is ``additive``; one that touches existing text is
  ``modifying`` and the UI/API flags it loudly.
* **Acceptance** splices the proposal into the master and writes ONE new master revision — so the master
  stays the single true copy, and each accepted enhancement records which sections it authored. That
  section→enhancement map is the "links to the enhancements" the master copy carries (``provenance``).
* **Drift** guards the stale case: a proposal is written against a base revision; if the master's
  targeted sections moved on since then, the proposal is flagged rather than silently clobbering.

Pure functions only (no DB, no I/O) so the whole thing is unit-testable; the API layer loads/persists.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional, Sequence

from .section_merge import split_sections, _norm, _norm_body, _INTRO_KEY

# Impact kinds — what an enhancement does to the master as a whole.
KIND_ADDITIVE = "additive"      # only introduces sections the master does not have
KIND_MODIFYING = "modifying"    # rewrites and/or removes existing master sections
KIND_NO_CHANGE = "no_change"    # everything it proposes is already what the master says

# Per-section statuses (a subset of section_merge's vocabulary, minus draft-only "removed by omission").
STATUS_ADDED = "added"
STATUS_MODIFIED = "modified"
STATUS_REMOVED = "removed"
STATUS_UNCHANGED = "unchanged"

_HEADING_LINE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*$")
_EXCERPT_CHARS = 400


def _excerpt(body: Optional[str]) -> Optional[str]:
    """A short, stable preview of a section body for list/diff UIs (full text is fetched on demand)."""
    if body is None:
        return None
    b = body.strip()
    return b if len(b) <= _EXCERPT_CHARS else b[:_EXCERPT_CHARS].rstrip() + "…"


def resolve_target(master_md: str, target: Optional[str]) -> Optional[str]:
    """Resolve a caller-supplied section reference to a master section KEY, or None if it doesn't exist.

    Accepts either the key itself (``"overview"``, ``"overview#2"``) or the heading text as written
    (``"## Overview"``, ``"Overview"``) — the UI has the heading, integrations tend to have the key."""
    if not target:
        return None
    keys = {s["key"] for s in split_sections(master_md)}
    raw = target.strip()
    if raw in keys:
        return raw
    m = _HEADING_LINE.match(raw)
    if m:
        raw = m.group(2)
    norm = _norm(raw)
    return norm if norm in keys else None


def normalize_proposal(
    *, title: str, proposed_text: str, master_md: str, target_key: Optional[str] = None,
) -> str:
    """Turn what a person typed into markdown that can be matched against (and merged into) the master.

    Three shapes, all common:

    1. ``target_key`` names an existing master section and the body has no heading of its own → the body
       is the replacement for that section, so we re-attach the master's heading line (at the master's
       own level, so nesting survives).
    2. The body already starts with a heading → it is self-describing (one or more sections); use as-is.
    3. Neither → it is a brand-new section; the enhancement's ``title`` becomes its ``##`` heading.

    Returning markdown (rather than a parsed structure) keeps the stored proposal human-readable and
    lets every downstream step reuse the same section splitter."""
    body = (proposed_text or "").strip()
    if not body:
        return ""

    first = body.splitlines()[0]
    starts_with_heading = bool(_HEADING_LINE.match(first))

    if target_key:
        target = next((s for s in split_sections(master_md) if s["key"] == target_key), None)
        if target is not None:
            if target["key"] == _INTRO_KEY:
                # The master's preamble has no heading — the body IS the section.
                return body
            heading_line = "#" * int(target["level"] or 2) + " " + target["heading"]
            if starts_with_heading and _norm(_HEADING_LINE.match(first).group(2)) == _norm(target["heading"]):
                return body  # the author already restated the heading — don't double it
            return heading_line + "\n" + body

    if starts_with_heading:
        return body
    return f"## {(title or 'Enhancement').strip()}\n{body}"


def detect_impact(
    master_md: str, proposed_md: str, removed_sections: Optional[Sequence[str]] = None,
) -> dict:
    """Classify a proposal against the master: which sections it adds, rewrites, or drops.

    This is the detection the issue asks for — "if it's changing an existing portion of the document then
    we should be able to identify it". Returns::

        {"kind": additive|modifying|no_change,
         "sections": [{key, heading, level, status, master_excerpt, proposed_excerpt}],
         "touched_keys": [...],        # keys it actually changes (added + modified + removed)
         "modified_keys": [...],       # the subset that rewrites/removes EXISTING master text
         "added_keys": [...]}

    Order follows the proposal, with requested removals appended. Unchanged entries are reported (so a
    reviewer can see the author included them) but never counted as touched."""
    master = split_sections(master_md)
    master_by = {s["key"]: s for s in master}
    removed = [k for k in (removed_sections or []) if k in master_by]

    sections: list[dict] = []
    added_keys: list[str] = []
    modified_keys: list[str] = []

    for s in split_sections(proposed_md):
        if s["key"] in removed:
            continue  # an explicit removal wins over a restatement of the same section
        m = master_by.get(s["key"])
        if m is None:
            status = STATUS_ADDED
            added_keys.append(s["key"])
        elif _norm_body(m["body"]) != _norm_body(s["body"]):
            status = STATUS_MODIFIED
            modified_keys.append(s["key"])
        else:
            status = STATUS_UNCHANGED
        sections.append({
            "key": s["key"], "heading": s["heading"], "level": s["level"], "status": status,
            "master_excerpt": _excerpt(m["body"]) if m else None,
            "proposed_excerpt": _excerpt(s["body"]),
        })

    for k in removed:
        m = master_by[k]
        modified_keys.append(k)
        sections.append({
            "key": k, "heading": m["heading"], "level": m["level"], "status": STATUS_REMOVED,
            "master_excerpt": _excerpt(m["body"]), "proposed_excerpt": None,
        })

    touched = added_keys + modified_keys
    kind = KIND_MODIFYING if modified_keys else (KIND_ADDITIVE if added_keys else KIND_NO_CHANGE)
    return {
        "kind": kind,
        "sections": sections,
        "touched_keys": touched,
        "modified_keys": modified_keys,
        "added_keys": added_keys,
    }


def apply_to_master(
    master_md: str, proposed_md: str, removed_sections: Optional[Sequence[str]] = None,
) -> str:
    """The master body with this enhancement applied — the ONLY way an enhancement changes the master.

    Master order is preserved (so an additive enhancement never reshuffles the document): existing
    sections are rewritten in place, requested removals are dropped, and brand-new sections land after
    their predecessor from the proposal when that predecessor still exists, else at the end."""
    removed = set(removed_sections or [])
    master = split_sections(master_md)
    proposal = split_sections(proposed_md)
    proposal_by = {s["key"]: s for s in proposal}
    master_keys = {s["key"] for s in master}

    merged: list[list] = []  # [key, body]
    for s in master:
        if s["key"] in removed:
            continue
        p = proposal_by.get(s["key"])
        merged.append([s["key"], p["body"] if p else s["body"]])

    proposal_order = [s["key"] for s in proposal]
    for p in proposal:
        if p["key"] in master_keys or p["key"] in removed:
            continue
        pos = proposal_order.index(p["key"])
        insert_at = len(merged)
        for pk in reversed(proposal_order[:pos]):
            hit = next((i for i, (mk, _) in enumerate(merged) if mk == pk), None)
            if hit is not None:
                insert_at = hit + 1
                break
        merged.insert(insert_at, [p["key"], p["body"]])

    return ("\n\n".join(b for _, b in merged if b).strip() + "\n") if merged else ""


def drifted_keys(base_md: str, master_md: str, keys: Iterable[str]) -> list[str]:
    """Of ``keys``, the ones the master changed since the proposal's base revision.

    A non-empty result means the enhancement was written against text that has since moved on — the
    author should re-base rather than have their proposal silently overwrite someone else's edit."""
    base_by = {s["key"]: s for s in split_sections(base_md)}
    master_by = {s["key"]: s for s in split_sections(master_md)}
    out: list[str] = []
    for k in keys or []:
        b, m = base_by.get(k), master_by.get(k)
        if b is None and m is None:
            continue  # a section this enhancement introduces — nothing to drift from
        if b is None or m is None or _norm_body(b["body"]) != _norm_body(m["body"]):
            out.append(k)
    return out


def master_provenance(master_md: str, applied: Sequence[dict]) -> dict:
    """The master copy, section by section, WITH the enhancements that authored each section.

    ``applied`` is the accepted enhancements, oldest first, each ``{..., "keys": [section keys]}`` where
    ``keys`` are the sections it AUTHORED — added or rewritten. Sections it merely deleted are not
    authorship, so a pure removal carries no keys and links nowhere. Any other fields pass through
    verbatim, so the API decides the link shape. Returns::

        {"sections": [{key, heading, level, body, enhancements: [...]}],
         "unanchored": [...]}   # accepted enhancements whose sections no longer exist in the master

    ``unanchored`` matters: a later edit can rename or drop a section an enhancement introduced, and
    silently losing that link would make the master's history lie."""
    sections = split_sections(master_md)
    live_keys = {s["key"] for s in sections}
    by_key: dict[str, list[dict]] = {}
    unanchored: list[dict] = []

    for e in applied or []:
        claimed = list(e.get("keys") or [])
        link = {k: v for k, v in e.items() if k != "keys"}
        if not claimed:
            continue  # authored no surviving section by design (e.g. a pure removal) — nothing to link
        live = [k for k in claimed if k in live_keys]
        if not live:
            unanchored.append(link)
            continue
        for k in live:
            by_key.setdefault(k, []).append(link)

    return {
        "sections": [{
            "key": s["key"], "heading": s["heading"], "level": s["level"], "body": s["body"],
            "enhancements": by_key.get(s["key"], []),
        } for s in sections],
        "unanchored": unanchored,
    }
