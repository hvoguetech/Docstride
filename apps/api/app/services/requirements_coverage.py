"""Requirements-coverage engine — how far each spec clause has been delivered.

A pure, advisory read model (no tables, nothing gates on it). For each
:class:`AcceptanceCriterion` (a PRD clause) it looks at the clause's status and its implementing
work, and assigns exactly ONE bucket:

    waived        a human waived the clause — shown, excluded from the denominator
    done          the clause is met AND its implementing work is merged
    met_unmerged  the clause is met, but the implementing PR isn't merged yet (or there is none)
    in_progress   not met yet, but an issue implements it
    not_started   not met and no issue implements it

Implementing work = the AC's own linked issue, else its section's linked issue, else any issue
linked to the document; "merged" = that issue has a LinkedPullRequest in state 'merged'.

(This used to bucket clauses by CI test results; the CI feature was removed, so coverage now
reflects delivery — acceptance criteria and the issues that implement them.)
"""

from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from ..models.document import AcceptanceCriterion, SpecSection, ACStatus
from ..models.linked_pr import LinkedPullRequest
from ..models.reference import issue_document_table

# ── coverage buckets ────────────────────────────────────────────────────────────
BUCKET_DONE = "done"
BUCKET_MET_UNMERGED = "met_unmerged"
BUCKET_IN_PROGRESS = "in_progress"
BUCKET_NOT_STARTED = "not_started"
BUCKET_WAIVED = "waived"

_COUNTED = (BUCKET_DONE, BUCKET_MET_UNMERGED, BUCKET_IN_PROGRESS, BUCKET_NOT_STARTED, BUCKET_WAIVED)


def _status_value(v) -> str:
    """Enum-or-str → plain string (ACStatus/ACCategory may be enums)."""
    return v.value if hasattr(v, "value") else v


# ── batched data gather (one pass for a set of documents) ─────────────────────────


class _CoverageData:
    """All the rows needed for a set of documents, fetched in a few queries so per-AC
    bucketing needs no further DB round-trips."""

    def __init__(self, sections: list, acs_by_section: dict, merged_issue_ids: set,
                 doc_issue_ids_by_doc: dict):
        self.sections = sections
        self.acs_by_section = acs_by_section
        self.merged_issue_ids = merged_issue_ids
        self.doc_issue_ids_by_doc = doc_issue_ids_by_doc


def _gather(db: Session, doc_ids: list) -> _CoverageData:
    if not doc_ids:
        return _CoverageData([], {}, set(), {})

    sections = (
        db.query(SpecSection)
        .filter(SpecSection.document_id.in_(doc_ids))
        .order_by(SpecSection.position)
        .all()
    )
    section_ids = [s.id for s in sections]

    acs_by_section: dict = {}
    if section_ids:
        for ac in (
            db.query(AcceptanceCriterion)
            .filter(AcceptanceCriterion.section_id.in_(section_ids))
            .order_by(AcceptanceCriterion.position)
            .all()
        ):
            acs_by_section.setdefault(ac.section_id, []).append(ac)

    # Issues reachable from a clause: its own linked issue, its section's, or any issue linked
    # to the document.
    doc_issue_ids_by_doc: dict = {}
    for did, iid in db.execute(
        issue_document_table.select().with_only_columns(
            issue_document_table.c.document_id, issue_document_table.c.issue_id
        ).where(issue_document_table.c.document_id.in_(doc_ids))
    ).all():
        doc_issue_ids_by_doc.setdefault(did, set()).add(iid)

    all_acs = [ac for acs in acs_by_section.values() for ac in acs]
    all_issue_ids = {iid for ids in doc_issue_ids_by_doc.values() for iid in ids}
    all_issue_ids |= {s.linked_issue_id for s in sections if s.linked_issue_id}
    all_issue_ids |= {ac.linked_issue_id for ac in all_acs if ac.linked_issue_id}
    merged_issue_ids: set = set()
    if all_issue_ids:
        for (iid,) in (
            db.query(LinkedPullRequest.issue_id)
            .filter(LinkedPullRequest.issue_id.in_(all_issue_ids), LinkedPullRequest.state == "merged")
            .distinct()
            .all()
        ):
            merged_issue_ids.add(iid)

    return _CoverageData(sections, acs_by_section, merged_issue_ids, doc_issue_ids_by_doc)


# ── per-AC resolution + bucketing ─────────────────────────────────────────────────


def _implementing_issues(ac: AcceptanceCriterion, section: SpecSection, doc_id, data: _CoverageData) -> set:
    """The issues that implement this clause — the AC's own, else its section's, else the doc's."""
    if ac.linked_issue_id:
        return {ac.linked_issue_id}
    if section is not None and section.linked_issue_id:
        return {section.linked_issue_id}
    return set(data.doc_issue_ids_by_doc.get(doc_id, set()))


def _bucket(ac: AcceptanceCriterion, has_issue: bool, merged: bool) -> tuple[str, list[str]]:
    status = _status_value(ac.status)
    if status == ACStatus.waived.value:
        return BUCKET_WAIVED, ["waived by a human"]
    if status == ACStatus.met.value:
        if merged:
            return BUCKET_DONE, ["met, and the implementing work is merged"]
        return BUCKET_MET_UNMERGED, ["met, but the implementing PR isn't merged yet"
                                     if has_issue else "met, but no issue implements it"]
    if has_issue:
        return BUCKET_IN_PROGRESS, ["an issue implements this clause; not met yet"]
    return BUCKET_NOT_STARTED, ["no issue implements this clause yet"]


def _empty_summary() -> dict:
    return {"total": 0, "waived": 0, "done": 0, "met_unmerged": 0, "in_progress": 0,
            "not_started": 0, "pct_done": None}


def _pct(done: int, denom: int) -> Optional[int]:
    return round(100 * done / denom) if denom else None


# ── public API ────────────────────────────────────────────────────────────────


def compute_coverage(db: Session, repository_id, documents: Iterable, *, detail: bool = False) -> dict:
    """Coverage for a set of documents, keyed by str(document.id).

    Each value is ``{document_id, title, readiness, summary[, sections]}``.
    ``detail=False`` (board/rollup) omits the per-clause ``sections`` payload.
    ``repository_id`` is accepted for call-site compatibility (all data is document-scoped).
    """
    documents = list(documents)
    data = _gather(db, [d.id for d in documents])
    sections_by_doc: dict = {}
    for s in data.sections:
        sections_by_doc.setdefault(s.document_id, []).append(s)

    out: dict = {}
    for doc in documents:
        summary = _empty_summary()
        section_payload: list[dict] = []
        for section in sections_by_doc.get(doc.id, []):
            crit_payload: list[dict] = []
            for ac in data.acs_by_section.get(section.id, []):
                issues = _implementing_issues(ac, section, doc.id, data)
                merged = bool(issues & data.merged_issue_ids)
                bucket, reasons = _bucket(ac, bool(issues), merged)
                summary["total"] += 1
                summary[bucket] += 1
                if detail:
                    crit_payload.append({
                        "ac_id": str(ac.id),
                        "ref": ac.ref,
                        "description": ac.description,
                        "category": _status_value(ac.category),
                        "status": _status_value(ac.status),
                        "verification_method": ac.verification_method,
                        "bucket": bucket,
                        "reasons": reasons,
                        "has_issue": bool(issues),
                        "merged": merged,
                    })
            if detail:
                section_payload.append({
                    "section_id": str(section.id),
                    "title": section.title,
                    "status": section.status,
                    "criteria": crit_payload,
                })
        summary["pct_done"] = _pct(summary["done"], summary["total"] - summary["waived"])

        entry = {
            "document_id": str(doc.id),
            "title": doc.title,
            "readiness": _status_value(doc.readiness),
            "summary": summary,
        }
        if detail:
            entry["sections"] = section_payload
        out[str(doc.id)] = entry
    return out


def compute_document_coverage(db: Session, repository_id, document) -> dict:
    """Full, per-clause coverage map for a single document (the spec board view)."""
    return compute_coverage(db, repository_id, [document], detail=True)[str(document.id)]


def pct_done_by_document(db: Session, repository_id, documents: Iterable) -> dict:
    """``{str(doc.id): pct_done|None}`` — for the specs-overview board column."""
    cov = compute_coverage(db, repository_id, documents, detail=False)
    return {doc_id: c["summary"]["pct_done"] for doc_id, c in cov.items()}


def aggregate_summaries(summaries: Iterable[dict]) -> dict:
    """Roll several document summaries into one (release-level total)."""
    agg = _empty_summary()
    for s in summaries:
        for k in ("total",) + _COUNTED:
            agg[k] += s.get(k, 0)
    agg["pct_done"] = _pct(agg["done"], agg["total"] - agg["waived"])
    return agg
