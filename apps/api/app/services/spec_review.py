"""Advisory spec review (atlas #263 §3 — the judgmental layer, kept separate from deterministic lints).

Independent reviewer LENSES (requirements / security / architecture / acceptance) run IN PARALLEL
(``asyncio.to_thread`` over the sync ``call_llm``) so no reviewer silently vetoes another, then a
reconciliation pass flags genuine CONFLICTS for a human to arbitrate. Findings ADVISE only — they
never gate release. Persisted as ``SpecReviewFinding`` rows a human resolves (accept/dismiss).
"""

from __future__ import annotations

import asyncio
import re
from typing import Optional

from sqlalchemy.orm import Session

from .llm import call_llm
from .structured_output import extract_json

_BODY_CAP = 12000  # chars of spec fed to each reviewer

_JSON_TAIL = (
    ' Output ONLY JSON: {"findings":[{"severity":"info|warning","title":"<short>",'
    '"detail":"<why + where in the spec>"}]}. Returning an empty list is a valid, good answer — '
    "do NOT invent issues. Advisory only; never demand a decision the spec deliberately defers "
    "(a marked Open question is a passing state, not a problem)."
)

# (lens, system-prompt) — order only affects display grouping.
_LENSES: list[tuple[str, str]] = [
    ("requirements",
     "You review a product specification for REQUIREMENTS quality. Flag requirements that are vague "
     "or unmeasurable where they should be concrete, missing edge cases, and acceptance criteria that "
     "aren't objectively testable." + _JSON_TAIL),
    ("security",
     "You review a product specification for SECURITY. Flag auth/permission gaps, sensitive-data "
     "handling issues, and bypasses (e.g. a password reset that skips MFA), and missing safeguards on "
     "sensitive operations." + _JSON_TAIL),
    ("architecture",
     "You review a product specification for ARCHITECTURE and internal CONSISTENCY. Flag contradictions "
     "(e.g. an offline mode that conflicts with a stated real-time requirement), infeasible "
     "combinations, and scalability tensions." + _JSON_TAIL),
    ("acceptance",
     "You review a product specification's ACCEPTANCE CRITERIA. Flag functional requirements with no "
     "testable acceptance criterion, criteria that can't be objectively verified, and ambiguous "
     "Given/When/Then." + _JSON_TAIL),
]

_RECONCILE = (
    "You reconcile findings from independent reviewers of a product specification. Identify GENUINE "
    "CONFLICTS — two requirements or findings that cannot BOTH be satisfied (e.g. security wants MFA "
    "on password reset, UX wants fewer steps). Do NOT restate individual findings; only real tensions "
    'that need a human decision. Output ONLY JSON: {"conflicts":[{"title":"<short>","detail":"<the '
    'tension + the decision a human must make>"}]}. Empty is fine.'
)


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower())


def _parse_list(raw: Optional[str], key: str) -> list[dict]:
    data = extract_json(raw or "")
    if isinstance(data, dict):
        items = data.get(key) or data.get("findings") or data.get("conflicts") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    out: list[dict] = []
    for it in items:
        if isinstance(it, dict) and (it.get("title") or "").strip():
            out.append(it)
    return out


def _to_dict(r) -> dict:
    return {
        "id": str(r.id), "lens": r.lens, "severity": r.severity, "title": r.title,
        "detail": r.detail or "", "status": r.status, "resolution": r.resolution,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _persist(db: Session, document, revision_id, findings: list[dict]) -> list:
    from ..models.spec_review_finding import SpecReviewFinding
    # Respect prior human decisions: don't re-surface anything already dismissed (by normalized title).
    dismissed = {
        _norm(r.title) for r in db.query(SpecReviewFinding).filter(
            SpecReviewFinding.document_id == document.id,
            SpecReviewFinding.status == "dismissed").all()
    }
    # Fresh run: clear prior OPEN findings; keep resolved ones as the decision record.
    db.query(SpecReviewFinding).filter(
        SpecReviewFinding.document_id == document.id,
        SpecReviewFinding.status == "open").delete(synchronize_session=False)
    created, seen = [], set()
    for f in findings:
        title = (f.get("title") or "").strip()[:500]
        if not title:
            continue
        n = _norm(title)
        if n in dismissed or n in seen:
            continue
        seen.add(n)
        row = SpecReviewFinding(
            document_id=document.id, revision_id=revision_id,
            lens=(f.get("lens") or "requirements"),
            severity=("info" if f.get("severity") == "info" else "warning"),
            title=title, detail=(f.get("detail") or "").strip(), status="open")
        db.add(row)
        created.append(row)
    db.commit()
    for r in created:
        db.refresh(r)
    return created


async def run_review(db: Session, document, creds) -> list[dict]:
    """Run the reviewer lenses in parallel + a conflict pass; persist fresh OPEN findings; return them.
    Best-effort: a lens that returns nothing (or fails) just contributes no findings."""
    from ..models.document import DocumentRevision
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == document.current_revision_id).first())
    body = ((rev.content_text if rev else "") or "").strip()
    if not body:
        return []
    user = f'Spec title: {document.title}\n\n"""\n{body[:_BODY_CAP]}\n"""'

    async def _lens(name: str, system: str):
        raw = await asyncio.to_thread(call_llm, system, user, model=creds.model, api_key=creds.api_key)
        return name, _parse_list(raw, "findings")

    results = await asyncio.gather(*[_lens(n, s) for n, s in _LENSES])
    findings: list[dict] = []
    for name, fs in results:
        for f in fs:
            f["lens"] = name
            findings.append(f)

    if findings:  # reconcile only when there's something to conflict
        summary = "\n".join(f"- [{f['lens']}] {f.get('title', '')}" for f in findings)
        rec = await asyncio.to_thread(
            call_llm, _RECONCILE, f"{user}\n\nReviewer findings:\n{summary}",
            model=creds.model, api_key=creds.api_key)
        for c in _parse_list(rec, "conflicts"):
            c["lens"] = "conflict"
            c["severity"] = "warning"
            findings.append(c)

    return [_to_dict(r) for r in _persist(db, document, str(rev.id) if rev else None, findings)]


def persist_external_findings(db: Session, document, findings: list[dict]) -> list[dict]:
    """Persist findings produced by an EXTERNAL review agent (capability override) the same way the
    in-app lenses do — so they get ids + a status and can be accepted/dismissed. Returns the rows."""
    from ..models.document import DocumentRevision
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == document.current_revision_id).first())
    return [_to_dict(r) for r in _persist(db, document, str(rev.id) if rev else None, findings)]
