"""Parse issue references out of commit/PR text (Phase 0 of repo-agnostic linking).

Pure and I/O-free — no DB, no models. Extracts three reference forms from commit
messages and PR titles/bodies (docs/issue-linking-plan.md §2):

  - QUALIFIED  ``owner/project#N``   — globally unambiguous; points at a platform
                                        project + issue number, from any repo.
  - BEAD       ``bd:<id>``           — a bead/global issue id, behind an explicit
                                        ``bd:`` marker (bare ids like ``atlas-s25.3``
                                        are too prose-like to parse without one).
  - KEY        ``DP-9``              — an issue ID (project identifier + number); also
                                        inside branch names like ``feature/dp-9-fix``.
  - BARE       ``#N``                — fallback; only meaningful when the source repo
                                        maps to exactly one project (resolved later).

The resolver (Phase 1) turns these into issues, scoped to the installation's
workspace. This module only classifies text → structured refs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

QUALIFIED = "qualified"
BEAD = "bead"
BARE = "bare"
KEY = "key"

# owner/project#N — the negative lookbehind rejects a leading word/./-/ so we don't
# match inside a URL path (e.g. github.com/owner/project#42) or a longer a/b/c#1.
_QUALIFIED_RE = re.compile(
    r"(?<![\w./-])([A-Za-z0-9][A-Za-z0-9._-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)#(\d+)\b"
)
# bd:<id> — id is a slug like atlas-s25.3 (letters/digits/._- , must end alphanumeric).
_BEAD_RE = re.compile(r"(?<!\w)bd:([A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9])", re.IGNORECASE)
# Standalone #N — lookbehind rejects a preceding word/./-/# so qualified refs and
# URLs (…atlas#42) don't also register as bare.
_BARE_RE = re.compile(r"(?<![\w./#-])#(\d+)\b")
# DP-9 — an issue ID: 2–6 letters/digits starting with a letter, a hyphen and the number. A preceding word
# character, dot, # or hyphen rules out things like v1.0-2 or abc-def-3; a "/" is allowed (branch names).
_KEY_RE = re.compile(r"(?<![\w.#-])([A-Za-z][A-Za-z0-9]{1,5})-(\d+)(?![\w])")


@dataclass(frozen=True)
class Ref:
    """A parsed issue reference. ``kind`` selects which fields are populated."""
    kind: str
    number: Optional[int] = None      # QUALIFIED, BARE
    owner: Optional[str] = None       # QUALIFIED
    project: Optional[str] = None     # QUALIFIED; KEY: the project identifier (upper-case)
    bead_id: Optional[str] = None     # BEAD
    raw: str = ""

    def _key(self) -> tuple:
        if self.kind == QUALIFIED:
            return (QUALIFIED, (self.owner or "").lower(), (self.project or "").lower(), self.number)
        if self.kind == BEAD:
            return (BEAD, (self.bead_id or "").lower())
        if self.kind == KEY:
            return (KEY, (self.project or "").upper(), self.number)
        return (BARE, self.number)


def parse_references(*texts: Optional[str]) -> list[Ref]:
    """Extract all issue references from the given texts, de-duplicated, first-seen order.

    Qualified refs are matched first so a ``owner/project#N`` never also surfaces as a
    bare ``#N`` (the bare pattern's lookbehind already prevents that, but ordering keeps
    the qualified form as the canonical one)."""
    out: list[Ref] = []
    seen: set = set()

    def _add(ref: Ref) -> None:
        k = ref._key()
        if k not in seen:
            seen.add(k)
            out.append(ref)

    for text in texts:
        if not text:
            continue
        for m in _QUALIFIED_RE.finditer(text):
            try:
                num = int(m.group(3))
            except (ValueError, TypeError):
                continue
            _add(Ref(kind=QUALIFIED, owner=m.group(1), project=m.group(2),
                     number=num, raw=m.group(0)))
        for m in _BEAD_RE.finditer(text):
            _add(Ref(kind=BEAD, bead_id=m.group(1), raw=m.group(0)))
        for m in _KEY_RE.finditer(text):
            _add(Ref(kind=KEY, project=m.group(1).upper(), number=int(m.group(2)), raw=m.group(0)))
        for m in _BARE_RE.finditer(text):
            try:
                num = int(m.group(1))
            except (ValueError, TypeError):
                continue
            _add(Ref(kind=BARE, number=num, raw=m.group(0)))

    return out


def bare_numbers(refs: list[Ref]) -> set[int]:
    """Convenience: the set of bare ``#N`` numbers among parsed refs."""
    return {r.number for r in refs if r.kind == BARE and r.number is not None}
