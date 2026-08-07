"""Document-structure rule engine (atlas #407).

Evaluates a document's BODY against its Document Type's nested structure + per-node rules
(parsed in #406). Deterministic + keyless (no LLM). This adds the CONTENT rules — `non_empty`,
`min_items:N`, `must_contain:table|code|link|image`, `measurable` — on top of the existing
presence report (`_build_structure_report` already shows present/weak/missing per section, so this
engine deliberately does NOT re-report `required` presence). The `ac`/`ears` rules are handled by
their own checks and folded in by S3 (#408); `quality` is the LLM layer.

Findings are advisory and surface on the structure panel next to the section report.
"""

from __future__ import annotations

import re

_HEADING = re.compile(r"^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_CODE = re.compile(r"```")
_LINK = re.compile(r"\[[^\]]+\]\([^)]+\)|https?://")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_NUM = re.compile(r"\d")

# Rules handled elsewhere — presence by the section report; ac/ears/quality by S3 / the LLM.
_SKIP = {"required", "optional", "ac", "ac_required", "ears", "quality"}


# A line that DEFINES a stable ID — the ID leads the line (after an optional heading marker, bullet,
# or bold), so "verifies FR-1" mentions mid-line don't count. NG before G in the alternation so
# "NG-1" matches NG, not G.
_ID_DEF = re.compile(
    r"^\s{0,3}(?:#{1,6}\s+)?(?:[-*+]|\d+[.)])?\s*(?:\*\*)?\s*((?:AC|NFR|FR|NG|G)-\d+)\b",
    re.IGNORECASE,
)


def duplicate_id_findings(body_md: str) -> list[dict]:
    """Integrity check (atlas #263): every stable ID (G-N/NG-N/FR-N/NFR-N/AC-N) must be defined
    exactly once. Flags any that lead more than one body line — the class of bug behind duplicate
    acceptance criteria (a writer/refiner re-emit, or a bad manual edit). Counts only DEFINING lines,
    so cross-references ("verifies FR-1") don't trip it. Pure. Returns rule_violation-shaped dicts."""
    counts: dict[str, int] = {}
    order: list[str] = []
    for line in (body_md or "").splitlines():
        m = _ID_DEF.match(line)
        if not m:
            continue
        rid = m.group(1).upper()
        if rid not in counts:
            order.append(rid)
        counts[rid] = counts.get(rid, 0) + 1
    return [
        {"path": "Document", "title": rid, "rule": "duplicate_id",
         "message": f"defined {counts[rid]} times — keep one"}
        for rid in order if counts[rid] > 1
    ]


# A reference to a requirement from an acceptance criterion — the "**AC-1** (verifies FR-1): …"
# convention. Captures the referenced ID.
_ID_REF = re.compile(r"\bverifies\s+((?:AC|NFR|FR|NG|G)-\d+)\b", re.IGNORECASE)
# Unresolved placeholder markers left inline — an UNMARKED gap (a tracked Open question lives in the
# clarifying-questions panel, NOT the body, so this doesn't fight the "ambiguity is load-bearing" rule).
_MARKER = re.compile(r"(?<![\w?-])(TBD|TODO|FIXME|XXX|\?\?\?)(?![\w-])", re.IGNORECASE)


def _defined_ids(body_md: str) -> set[str]:
    out: set[str] = set()
    for line in (body_md or "").splitlines():
        m = _ID_DEF.match(line)
        if m:
            out.add(m.group(1).upper())
    return out


def _referenced_ids(body_md: str) -> set[str]:
    return {m.group(1).upper() for m in _ID_REF.finditer(body_md or "")}


def dangling_ref_findings(body_md: str) -> list[dict]:
    """Flag 'verifies FR-N' references whose target isn't defined anywhere — a dangling reference
    (an AC points at a requirement that doesn't exist). Pure."""
    defined = _defined_ids(body_md)
    out: list[dict] = []
    seen: set[str] = set()
    for m in _ID_REF.finditer(body_md or ""):
        rid = m.group(1).upper()
        if rid not in defined and rid not in seen:
            seen.add(rid)
            out.append({"path": "Document", "title": rid, "rule": "dangling_ref",
                        "message": f"referenced by 'verifies {rid}' but never defined"})
    return out


def orphan_requirement_findings(body_md: str) -> list[dict]:
    """Flag functional requirements (FR-N) that no acceptance criterion verifies (the essay's
    'FR-9 has no associated acceptance criteria'). Only runs when the doc uses the 'verifies'
    convention at all — so specs that don't use it aren't spammed. Pure."""
    referenced = _referenced_ids(body_md)
    if not referenced:
        return []
    defined = _defined_ids(body_md)
    return [
        {"path": "Document", "title": rid, "rule": "orphan_requirement",
         "message": "no acceptance criterion verifies it"}
        for rid in sorted(i for i in defined if i.startswith("FR-")) if rid not in referenced
    ]


def unresolved_marker_findings(body_md: str) -> list[dict]:
    """Flag unresolved placeholders (TBD/TODO/FIXME/XXX/???) left inline — an UNMARKED gap. One
    rolled-up finding (not per line) to keep the badge readable. Pure."""
    kinds: dict[str, int] = {}
    for m in _MARKER.finditer(body_md or ""):
        k = m.group(1).upper()
        kinds[k] = kinds.get(k, 0) + 1
    if not kinds:
        return []
    total = sum(kinds.values())
    label = ", ".join(f"{k}×{n}" for k, n in sorted(kinds.items()))
    return [{"path": "Document", "title": "Unresolved markers", "rule": "unresolved_marker",
             "message": f"{total} placeholder(s) in the body ({label}) — resolve, or move to Open questions"}]


def integrity_findings(body_md: str) -> list[dict]:
    """All deterministic body-integrity lints (atlas #263): duplicate stable IDs, dangling 'verifies'
    references, orphan functional requirements, and unresolved TBD/TODO markers. Advisory
    rule_violations that surface on the readiness badge. Pure — no template, no LLM, no DB."""
    return (duplicate_id_findings(body_md)
            + dangling_ref_findings(body_md)
            + orphan_requirement_findings(body_md)
            + unresolved_marker_findings(body_md))


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower())


def body_sections(body_md: str) -> dict[str, str]:
    """``{normalized_title: content}`` — the text under each ``##``..``######`` heading up to the
    next heading. Pure."""
    out: dict[str, str] = {}
    cur: str | None = None
    buf: list[str] = []

    def flush() -> None:
        if cur is not None:
            prev = out.get(cur, "")
            out[cur] = (prev + "\n" + "\n".join(buf)).strip() if prev else "\n".join(buf).strip()

    for line in (body_md or "").splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            cur = _norm(_COMMENT.sub("", m.group(2)))
            buf = []
        elif cur is not None:
            buf.append(line)
    flush()
    return out


def _heading_at(line: str):
    """(level, comment-stripped title) if `line` is an ATX heading (## .. ######), else None."""
    m = _HEADING.match(line)
    if not m:
        return None
    return len(m.group(1)), _COMMENT.sub("", m.group(2)).strip()


def _find_section(lines: list[str], section_title: str):
    """(start, end, level) of the section whose heading best-matches `section_title`, or None.
    Match is the SAME token-subset the #372 badge uses (so 'Requirements' finds 'Functional
    Requirements'). `end` is exclusive — the next heading at the same or higher level (or EOF)."""
    from .spec_writer import _norm_tokens
    want = _norm_tokens(section_title)
    if not want:
        return None
    heads = []  # (idx, level, tokens)
    for i, ln in enumerate(lines):
        h = _heading_at(ln)
        if h:
            heads.append((i, h[0], _norm_tokens(h[1])))
    target = next((h for h in heads if h[2] == want), None) \
        or next((h for h in heads if want <= h[2]), None)
    if target is None:
        return None
    ti, tlvl, _ = target
    end = len(lines)
    for (i, lvl, _t) in heads:
        if i > ti and lvl <= tlvl:
            end = i
            break
    return ti, end, tlvl


def extract_section(body_md: str, section_title: str) -> str | None:
    """The full markdown block (heading + body) of the section matching `section_title`, or None.
    Pure — used to scope a Spec Agent proposal to a single section (atlas — Spec Agent §3)."""
    lines = (body_md or "").splitlines()
    found = _find_section(lines, section_title)
    if found is None:
        return None
    ti, end, _ = found
    return "\n".join(lines[ti:end]).strip() or None


def splice_section(body_md: str, section_title: str, new_section_md: str) -> str:
    """Replace the section matching `section_title` with `new_section_md` (which should include its own
    heading); if no such section exists, append it. ONLY that section changes — every other line is
    preserved byte-for-byte. Pure. Same heading match as the structure badge/linter."""
    lines = (body_md or "").splitlines()
    block = (new_section_md or "").strip("\n").splitlines()
    found = _find_section(lines, section_title)
    if found is not None:
        ti, end, _ = found
        tail = ([""] + lines[end:]) if end < len(lines) else []
        spliced = lines[:ti] + block + tail
    else:
        sep = [""] if (lines and lines[-1].strip()) else []
        spliced = (lines + sep + block) if lines else block
    return "\n".join(spliced).strip() + "\n"


def _count_items(content: str) -> int:
    return sum(1 for ln in content.splitlines() if _BULLET.match(ln))


def eval_rule(rule: str, content: str) -> tuple[bool, str]:
    """``(ok, message)`` for one content rule against a section's content. Pure."""
    if rule == "non_empty":
        return bool(content.strip()), "Section is empty"
    if rule.startswith("min_items:"):
        try:
            n = int(rule.split(":", 1)[1])
        except ValueError:
            return True, ""
        c = _count_items(content)
        return c >= n, f"Needs at least {n} item(s); found {c}"
    if rule.startswith("must_contain:"):
        what = rule.split(":", 1)[1].strip().lower()
        checks = {
            "table": lambda c: any(_TABLE_SEP.match(ln) for ln in c.splitlines()),
            "code": lambda c: bool(_CODE.search(c)),
            "link": lambda c: bool(_LINK.search(c)),
            "image": lambda c: bool(_IMAGE.search(c)),
            "diagram": lambda c: bool(_IMAGE.search(c)) or "```" in c,
        }
        fn = checks.get(what)
        if fn is None:
            return True, ""
        return fn(content), f"Must contain a {what}"
    if rule == "measurable":
        return bool(_NUM.search(content)), "State a measurable number / threshold"
    return True, ""  # unknown → no-op


def conformance(template_nodes: list[dict], body_md: str) -> dict:
    """One structure-conformance pass over the nested template + body (pure). Returns
    ``{missing, rule_violations, conforms, issues}``:
    - ``missing`` — required sections (ALL levels; a subsection only when its parent is present) whose
      title isn't matched by any body heading;
    - ``rule_violations`` — content-rule failures (non_empty / min_items / must_contain / measurable)
      on present sections.
    ``conforms`` = no missing and no violations; ``issues`` = combined human-readable list (badges).
    THE single source of truth both structure surfaces consume. Presence + content lookup use the
    SAME token-subset match (`spec_writer._norm_tokens`) as the #372 badge — so 'Requirements'
    matches a 'Functional Requirements' heading and reads that heading's content."""
    from .spec_writer import _norm_tokens

    # (heading tokens, content) per body heading — one match drives both presence and content.
    sec_items = [(_norm_tokens(title), content) for title, content in body_sections(body_md).items()]

    def match(title: str):
        want = _norm_tokens(title)
        if not want:
            return None
        for toks, content in sec_items:
            if want <= toks:
                return content
        return None

    missing: list[dict] = []
    violations: list[dict] = []

    def walk(nodes: list[dict], path: list[str], parent_present: bool) -> None:
        for n in nodes:
            title = n.get("title", "")
            p = path + [title]
            content = match(title)
            is_present = content is not None
            if n.get("required", True) and not is_present and parent_present:
                missing.append({"path": " › ".join(p), "title": title})
            elif is_present:
                for r in (n.get("rules") or []):
                    if r in _SKIP:
                        continue
                    ok, msg = eval_rule(r, content or "")
                    if not ok:
                        violations.append({"path": " › ".join(p), "title": title, "rule": r, "message": msg})
            walk(n.get("children") or [], p, is_present)

    walk(template_nodes or [], [], True)
    # Body-wide integrity lints: duplicate IDs, dangling refs, orphan FRs, unresolved markers.
    violations.extend(integrity_findings(body_md))
    issues = ([f"Missing: {m['title']}" for m in missing]
              + [f"{v['title']} — {v['message']}" for v in violations])
    return {"missing": missing, "rule_violations": violations,
            "conforms": not missing and not violations, "issues": issues}


def conformance_for_document(db, document) -> dict:
    """Resolve a document's type structure + evaluate conformance on its current body. Adds
    ``checked`` (false when the type has no template) + ``template_slug``. Deterministic (no LLM).
    Consumed by both the structure report and the #372 Builder ``/structure-lint`` badge."""
    from ..models.document import DocumentRevision
    from . import document_template

    rev = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    body = rev.content_text if rev else ""
    slug = document.category.slug if getattr(document, "category", None) else None
    # Positional repository arg (matches the real signature AND the #372 tests' monkeypatch).
    slug_used, tree = document_template.resolve_sections(
        db, slug, getattr(document, "repository", None))
    if not tree:
        # No type template → skip structure, but still run the body-wide integrity lints so issues
        # (duplicate IDs, dangling refs, …) surface even on untyped docs (badge shows only when
        # there's something to report).
        dup = integrity_findings(body or "")
        return {"checked": bool(dup), "template_slug": slug_used, "conforms": not dup,
                "missing": [], "rule_violations": dup,
                "issues": [f"{v['title']} — {v['message']}" for v in dup]}
    return {"checked": True, "template_slug": slug_used, **conformance(tree, body or "")}
