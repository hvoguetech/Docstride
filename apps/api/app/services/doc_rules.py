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


def evaluate(template_nodes: list[dict], body_md: str) -> list[dict]:
    """Walk the template tree; for each PRESENT section evaluate its content rules against the body.
    Returns violation findings ``[{path, title, rule, message}]`` (empty = all rules pass). Pure.

    Presence: TOP-LEVEL section presence is the section report's job (and the #372 Builder badge), so
    it's not re-reported here. SUBSECTION (``###``) presence IS owned by this engine — a required
    subsection missing under a PRESENT parent is a violation (atlas #405 coordination: subsections
    aren't covered by the top-level presence checkers). Content rules apply to any present node."""
    body = body_sections(body_md)
    findings: list[dict] = []

    def walk(nodes: list[dict], path: list[str], depth: int, parent_present: bool) -> None:
        for n in nodes:
            title = n.get("title", "")
            nt = _norm(title)
            p = path + [title]
            present = nt in body
            if depth >= 1 and parent_present and n.get("required", True) and not present:
                findings.append({"path": " › ".join(p), "title": title, "rule": "required",
                                 "message": "Required subsection is missing"})
            elif present:
                content = body.get(nt, "")
                for r in (n.get("rules") or []):
                    if r in _SKIP:
                        continue
                    ok, msg = eval_rule(r, content)
                    if not ok:
                        findings.append({"path": " › ".join(p), "title": title, "rule": r, "message": msg})
            walk(n.get("children") or [], p, depth + 1, present)

    walk(template_nodes or [], [], 0, True)
    return findings


def findings_for_document(db, document) -> dict:
    """Resolve the document's type structure and evaluate its content rules on the current body.
    ``{violations, findings}``. Deterministic (no LLM)."""
    from ..models.document import DocumentRevision
    from . import document_template

    rev = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    body = rev.content_text if rev else ""
    slug = document.category.slug if getattr(document, "category", None) else None
    _used, tree = document_template.resolve_sections(
        db, slug, repository=getattr(document, "repository", None))
    findings = evaluate(tree, body or "")
    return {"violations": len(findings), "findings": findings}
