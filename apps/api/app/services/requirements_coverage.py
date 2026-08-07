"""Requirements-coverage engine — the spec → test → merged read model.

Everyone measures *code* coverage (which lines ran). This measures *requirements*
coverage: which PRD clauses (acceptance criteria) have a passing test **with teeth**
that is **merged into trunk**. It is a pure read model over data that already exists
— no new tables, and nothing gates on it (advisory).

For each :class:`AcceptanceCriterion` it walks the existing traceability chain::

    AcceptanceCriterion (the clause)
      → TestCaseSpec (acceptance_criterion_id, bound_test_identifier, status)
      → TestCase (identifier) → latest TestResult → CIRun
      → merged?  (the clause's implementing issue has a LinkedPullRequest state='merged')

and assigns exactly ONE bucket by the precedence in :func:`_bucket`.

Teeth = a **human-confirmed** automated test. A confirmed ``TestCaseSpec`` bound to a
real test, or an ``AcceptanceCriterion.verification_method`` of ``automated:<ref>``
(set by a human at approve_spec), both count. A merely *proposed* test spec, an
all-skipped test, or an AC met by hand does not — those are "vacuous".
"""

from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from ..models.document import AcceptanceCriterion, SpecSection, ACStatus
from ..models.test_case_spec import TestCaseSpec
from ..models.ci import TestCase, TestResult, CIRun
from ..models.linked_pr import LinkedPullRequest
from ..models.reference import issue_document_table
from .ci_acflip import _candidate_refs

# ── coverage buckets ────────────────────────────────────────────────────────────
BUCKET_FAILING = "failing"                    # a teeth test is red
BUCKET_ENFORCED = "enforced"                  # teeth test passing AND merged to trunk
BUCKET_PASSING_UNMERGED = "passing_unmerged"  # teeth test passing but PR not merged
BUCKET_VACUOUS = "vacuous"                    # test present but not enforcing
BUCKET_NO_TEST = "no_test"                    # no test covers this clause
BUCKET_WAIVED = "waived"                      # human waived — shown, excluded from denominator

# Buckets that count toward the coverage denominator (everything except waived).
_DENOM_BUCKETS = (
    BUCKET_FAILING, BUCKET_ENFORCED, BUCKET_PASSING_UNMERGED, BUCKET_VACUOUS, BUCKET_NO_TEST,
)

_AUTOMATED_PREFIX = "automated:"


def _status_value(v) -> str:
    """Enum-or-str → plain string (ACStatus/ACCategory may be enums)."""
    return v.value if hasattr(v, "value") else v


# ── batched data gather (one pass for a set of documents) ─────────────────────────


class _CoverageData:
    """All the traceability rows for a set of documents, fetched in a handful of
    repo-scoped queries so per-AC bucketing needs no further DB round-trips."""

    def __init__(
        self,
        sections: list[SpecSection],
        acs_by_section: dict,
        specs_by_ac: dict,
        cases_by_ident: dict,
        ref_to_case: dict,
        latest_result: dict,
        merged_issue_ids: set,
        doc_issue_ids_by_doc: dict,
    ):
        self.sections = sections
        self.acs_by_section = acs_by_section
        self.specs_by_ac = specs_by_ac
        self.cases_by_ident = cases_by_ident
        self.ref_to_case = ref_to_case
        self.latest_result = latest_result          # test_case_id → (status, ci_run_url)
        self.merged_issue_ids = merged_issue_ids
        self.doc_issue_ids_by_doc = doc_issue_ids_by_doc


def _gather(db: Session, repository_id, doc_ids: list) -> _CoverageData:
    if not doc_ids:
        return _CoverageData([], {}, {}, {}, {}, {}, set(), {})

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

    specs_by_ac: dict = {}
    for s in db.query(TestCaseSpec).filter(TestCaseSpec.document_id.in_(doc_ids)).all():
        if s.acceptance_criterion_id:
            specs_by_ac.setdefault(s.acceptance_criterion_id, []).append(s)

    # Every test reference we need to resolve: sha256 identifiers from bound specs,
    # plus the ref carried in an AC's automated verification_method.
    wanted_ident: set[str] = set()
    automated_refs: set[str] = set()
    all_acs = [ac for acs in acs_by_section.values() for ac in acs]
    for ac in all_acs:
        vm = (ac.verification_method or "").strip()
        if vm.startswith(_AUTOMATED_PREFIX):
            ref = vm[len(_AUTOMATED_PREFIX):].strip()
            if ref:
                wanted_ident.add(ref)      # an automated ref is often the sha256 itself
                automated_refs.add(ref)
        for s in specs_by_ac.get(ac.id, []):
            if s.bound_test_identifier:
                wanted_ident.add(s.bound_test_identifier.strip())

    cases_by_ident: dict = {}
    if wanted_ident:
        for tc in (
            db.query(TestCase)
            .filter(TestCase.repository_id == repository_id, TestCase.identifier.in_(wanted_ident))
            .all()
        ):
            cases_by_ident[tc.identifier] = tc

    # Automated refs that weren't a raw sha256 — resolve them the same way ci_acflip
    # does (file_path::test, class::test, …) so this map matches what actually flips ACs.
    ref_to_case: dict = {}
    unresolved = {r for r in automated_refs if r not in cases_by_ident}
    if unresolved:
        for tc in db.query(TestCase).filter(TestCase.repository_id == repository_id).all():
            for cand in _candidate_refs(tc.file_path, tc.class_name, tc.test_name, tc.params):
                if cand in unresolved:
                    ref_to_case[cand] = tc

    # Latest result per resolved test case (rows come newest-first; keep the first seen).
    case_ids = {tc.id for tc in cases_by_ident.values()} | {tc.id for tc in ref_to_case.values()}
    latest_result: dict = {}
    if case_ids:
        for tr, run_url in (
            db.query(TestResult, CIRun.github_run_url)
            .join(CIRun, TestResult.ci_run_id == CIRun.id)
            .filter(TestResult.test_case_id.in_(case_ids))
            .order_by(TestResult.created_at.desc())
            .all()
        ):
            if tr.test_case_id not in latest_result:
                latest_result[tr.test_case_id] = (tr.status, run_url)

    # Which implementing issues are merged to trunk. Issues reachable from a clause:
    # its section's linked issue, or any issue linked to the document.
    doc_issue_ids_by_doc: dict = {}
    for did, iid in db.execute(
        issue_document_table.select().with_only_columns(
            issue_document_table.c.document_id, issue_document_table.c.issue_id
        ).where(issue_document_table.c.document_id.in_(doc_ids))
    ).all():
        doc_issue_ids_by_doc.setdefault(did, set()).add(iid)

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

    return _CoverageData(
        sections, acs_by_section, specs_by_ac, cases_by_ident, ref_to_case,
        latest_result, merged_issue_ids, doc_issue_ids_by_doc,
    )


# ── per-AC resolution + bucketing ─────────────────────────────────────────────────


def _resolve_tests(ac: AcceptanceCriterion, data: _CoverageData) -> list[dict]:
    """The tests associated with a clause, each tagged with whether it has 'teeth'
    (human-confirmed) and its latest CI result."""
    tests: list[dict] = []
    for s in data.specs_by_ac.get(ac.id, []):
        ident = (s.bound_test_identifier or "").strip()
        if not ident:
            # A spec exists but was never bound to a real test — a weak signal.
            tests.append({"identifier": None, "spec_status": s.status, "teeth": False,
                          "last_status": None, "ci_run_url": None})
            continue
        tc = data.cases_by_ident.get(ident)
        last_status, ci_url = data.latest_result.get(tc.id, (None, None)) if tc else (None, None)
        tests.append({"identifier": ident, "spec_status": s.status,
                      "teeth": s.status == "confirmed", "last_status": last_status,
                      "ci_run_url": ci_url})

    vm = (ac.verification_method or "").strip()
    if vm.startswith(_AUTOMATED_PREFIX):
        ref = vm[len(_AUTOMATED_PREFIX):].strip()
        tc = data.cases_by_ident.get(ref) or data.ref_to_case.get(ref)
        last_status, ci_url = data.latest_result.get(tc.id, (None, None)) if tc else (None, None)
        # A human set an automated verification_method → it has teeth.
        tests.append({"identifier": ref, "spec_status": "automated_method", "teeth": True,
                      "last_status": last_status, "ci_run_url": ci_url})
    return tests


def _ac_merged(ac: AcceptanceCriterion, section: SpecSection, doc_id, data: _CoverageData) -> bool:
    """Is the clause's implementing work merged to trunk? Prefer the AC's own linked issue
    (AC-level attribution), then the section's linked issue; otherwise fall back to any
    issue linked to the document."""
    if ac.linked_issue_id:
        return ac.linked_issue_id in data.merged_issue_ids
    if section is not None and section.linked_issue_id:
        return section.linked_issue_id in data.merged_issue_ids
    return bool(data.doc_issue_ids_by_doc.get(doc_id, set()) & data.merged_issue_ids)


def _bucket(ac: AcceptanceCriterion, tests: list[dict], merged: bool) -> tuple[str, list[str]]:
    """Assign one bucket. Precedence: waived → failing → enforced/passing → vacuous → none."""
    if ac.status == ACStatus.waived:
        return BUCKET_WAIVED, ["waived by a human"]

    teeth = [t for t in tests if t["teeth"]]
    teeth_statuses = [t["last_status"] for t in teeth if t["last_status"]]

    if any(st in ("failed", "error") for st in teeth_statuses):
        return BUCKET_FAILING, ["a required test is failing"]
    if any(st == "passed" for st in teeth_statuses):
        if merged:
            return BUCKET_ENFORCED, ["passing test, merged to trunk"]
        return BUCKET_PASSING_UNMERGED, ["passing test, but the PR is not merged yet"]

    # No teeth pass/fail signal — decide between vacuous and no_test.
    reasons: list[str] = []
    teeth_no_run = any(t["last_status"] in (None, "skipped") for t in teeth)
    proposed = any(t["spec_status"] == "proposed" for t in tests)
    met_by_hand = ac.status == ACStatus.met and not teeth
    if teeth_no_run and teeth:
        reasons.append("test is bound but has not run (or only skipped)")
    if proposed:
        reasons.append("test spec is proposed, not yet confirmed")
    if met_by_hand:
        reasons.append("marked met by manual evidence, not enforced by a test")

    if teeth or proposed or met_by_hand:
        return BUCKET_VACUOUS, reasons or ["a test is present but not enforcing this clause"]
    return BUCKET_NO_TEST, ["no test covers this clause"]


def _representative_test(tests: list[dict]) -> Optional[dict]:
    """Pick the most informative test to surface: a teeth test with a result wins."""
    if not tests:
        return None
    ranked = sorted(
        tests,
        key=lambda t: (t["teeth"], t["last_status"] is not None),
        reverse=True,
    )
    best = ranked[0]
    return {
        "identifier": best["identifier"],
        "spec_status": best["spec_status"],
        "last_result": best["last_status"],
        "ci_run_url": best["ci_run_url"],
    }


def _empty_summary() -> dict:
    return {"total": 0, "waived": 0, "enforced": 0, "passing_unmerged": 0,
            "failing": 0, "vacuous": 0, "no_test": 0, "pct_enforced": None}


def _pct(enforced: int, denom: int) -> Optional[int]:
    return round(100 * enforced / denom) if denom else None


# ── public API ────────────────────────────────────────────────────────────────


def compute_coverage(db: Session, repository_id, documents: Iterable, *, detail: bool = False) -> dict:
    """Coverage for a set of documents, keyed by str(document.id).

    Each value is ``{document_id, title, readiness, summary[, sections]}``.
    ``detail=False`` (board/rollup) omits the per-clause ``sections`` payload.
    """
    documents = list(documents)
    doc_ids = [d.id for d in documents]
    data = _gather(db, repository_id, doc_ids)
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
                tests = _resolve_tests(ac, data)
                merged = _ac_merged(ac, section, doc.id, data)
                bucket, reasons = _bucket(ac, tests, merged)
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
                        "merged": merged,
                        "test": _representative_test(tests),
                    })
            if detail:
                section_payload.append({
                    "section_id": str(section.id),
                    "title": section.title,
                    "status": section.status,
                    "criteria": crit_payload,
                })
        denom = summary["total"] - summary["waived"]
        summary["pct_enforced"] = _pct(summary["enforced"], denom)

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


def pct_enforced_by_document(db: Session, repository_id, documents: Iterable) -> dict:
    """``{str(doc.id): pct_enforced|None}`` — for the specs-overview board column."""
    cov = compute_coverage(db, repository_id, documents, detail=False)
    return {doc_id: c["summary"]["pct_enforced"] for doc_id, c in cov.items()}


def aggregate_summaries(summaries: Iterable[dict]) -> dict:
    """Roll several document summaries into one (release-level total)."""
    agg = _empty_summary()
    for s in summaries:
        for k in ("total", "waived", "enforced", "passing_unmerged", "failing", "vacuous", "no_test"):
            agg[k] += s.get(k, 0)
    denom = agg["total"] - agg["waived"]
    agg["pct_enforced"] = _pct(agg["enforced"], denom)
    return agg
