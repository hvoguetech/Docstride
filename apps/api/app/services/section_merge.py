"""Section-level diff + selective merge for spec drafts (atlas: pick-and-choose merge).

Publish today promotes the WHOLE draft revision to live. This lets a human accept some section
changes and reject others at merge time. A "section" is purely structural — a Markdown heading line
and its body up to the next heading (any level) — so it works on any spec body without a stored
per-revision section model. Sections are keyed by normalized heading text (+ an occurrence index to
disambiguate duplicate headings); that key is how a section in the LIVE body is matched to the same
section in the DRAFT body.

Pure functions only (no DB) → fully unit-testable; the API layer loads the two bodies and persists
the merged result as a new current revision.
"""

from __future__ import annotations

import re

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*$")
_INTRO_KEY = "(intro)"


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").strip().lower())


def _norm_body(b: str) -> str:
    """Compare bodies ignoring trailing whitespace / blank-line noise (real content changes still show)."""
    return "\n".join(ln.rstrip() for ln in (b or "").strip().splitlines() if ln.strip())


def split_sections(md: str) -> list[dict]:
    """Ordered structural sections of a markdown body.

    Content before the first heading becomes an ``(intro)`` section (only when non-empty). Each section
    is ``{key, heading, level, body}`` where ``body`` includes the heading line + its content, trimmed.
    Keys are unique within the body — duplicate headings get ``…#2``, ``…#3`` — so live↔draft matching
    is stable."""
    lines = (md or "").splitlines()
    idxs = [i for i, ln in enumerate(lines) if _HEADING.match(ln)]
    out: list[dict] = []
    seen: dict[str, int] = {}

    def _key(heading: str) -> str:
        base = _norm(heading)
        n = seen.get(base, 0) + 1
        seen[base] = n
        return base if n == 1 else f"{base}#{n}"

    first = idxs[0] if idxs else len(lines)
    intro = "\n".join(lines[:first]).strip()
    if intro:
        out.append({"key": _INTRO_KEY, "heading": "", "level": 0, "body": intro})
    for j, start in enumerate(idxs):
        end = idxs[j + 1] if j + 1 < len(idxs) else len(lines)
        m = _HEADING.match(lines[start])
        heading = m.group(2).strip()
        out.append({
            "key": _key(heading),
            "heading": heading,
            "level": len(m.group(1)),
            "body": "\n".join(lines[start:end]).strip(),
        })
    return out


def diff_sections(live_md: str, draft_md: str) -> list[dict]:
    """Per-section diff between the live body and the draft body.

    Order follows the DRAFT (the proposed structure), with LIVE-only sections (ones the draft removed)
    appended. Each entry: ``{key, heading, level, status, live, draft}`` where ``status`` is
    ``added`` | ``removed`` | ``modified`` | ``unchanged``."""
    live = split_sections(live_md)
    draft = split_sections(draft_md)
    live_by = {s["key"]: s for s in live}
    draft_by = {s["key"]: s for s in draft}

    out: list[dict] = []
    for s in draft:
        l = live_by.get(s["key"])
        if l is None:
            status = "added"
        elif _norm_body(l["body"]) != _norm_body(s["body"]):
            status = "modified"
        else:
            status = "unchanged"
        out.append({"key": s["key"], "heading": s["heading"], "level": s["level"],
                    "status": status, "live": l["body"] if l else None, "draft": s["body"]})
    for s in live:
        if s["key"] not in draft_by:
            out.append({"key": s["key"], "heading": s["heading"], "level": s["level"],
                        "status": "removed", "live": s["body"], "draft": None})
    return out


def changed_keys(live_md: str, draft_md: str) -> set[str]:
    """Keys of sections that actually differ (added/removed/modified) — the set the UI offers toggles for."""
    return {d["key"] for d in diff_sections(live_md, draft_md) if d["status"] != "unchanged"}


def merge_sections(live_md: str, draft_md: str, accepted) -> str:
    """Build the merged body from ``accepted`` section keys.

    Preserves LIVE order (so rejecting everything reproduces live exactly): walk live sections applying
    accepted *modifications* in place and dropping accepted *removals*; rejected changes keep the live
    version. Then insert accepted *additions* (in draft, not live) after their draft-predecessor when
    that predecessor survived, else append. ``accepted`` is any iterable of section keys."""
    accepted = set(accepted or [])
    live = split_sections(live_md)
    draft = split_sections(draft_md)
    draft_by = {s["key"]: s for s in draft}
    live_keys = {s["key"] for s in live}

    merged: list[list] = []  # [key, body]
    for s in live:
        k = s["key"]
        if k in draft_by:
            d = draft_by[k]
            modified = _norm_body(s["body"]) != _norm_body(d["body"])
            merged.append([k, d["body"] if (modified and k in accepted) else s["body"]])
        elif k in accepted:
            continue  # draft removed this section and the removal is accepted → drop
        else:
            merged.append([k, s["body"]])  # removal rejected → keep live section

    # Accepted additions (draft-only sections), placed after their draft predecessor when possible.
    draft_order = [s["key"] for s in draft]
    for d in draft:
        if d["key"] in live_keys or d["key"] not in accepted:
            continue
        pos = draft_order.index(d["key"])
        insert_at = len(merged)  # default: append
        for pk in reversed(draft_order[:pos]):
            hit = next((i for i, (mk, _) in enumerate(merged) if mk == pk), None)
            if hit is not None:
                insert_at = hit + 1
                break
        merged.insert(insert_at, [d["key"], d["body"]])

    return ("\n\n".join(b for _, b in merged if b).strip() + "\n") if merged else ""
