"""Automated acceptance-criterion verification (c6g.5, plan §5).

On an issue-scoped CI ingest, acceptance criteria whose ``verification_method`` is
``automated:<test_ref>`` are flipped from the executed test results:

* the matching test **passed**  → AC ``met`` with ``evidence = github_run_url``
* the matching test **failed/errored** → AC ``not_met`` (evidence cleared)

``manual`` criteria are never touched (human-only). ``waived`` is a human decision
and is never overridden. This is the *only* place automated AC change state, and it
fires solely on a real CI run — never on an agent's say-so
(accountability-sits-with-humans).
"""

from __future__ import annotations

from typing import Iterable

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.document import AcceptanceCriterion, SpecSection, ACStatus
from ..models.reference import issue_document_table
from ..models.ci import compute_test_identifier

_AUTOMATED_PREFIX = "automated:"


def _candidate_refs(file_path, class_name, test_name, params) -> set[str]:
    """All the ways a human/agent might reference this test in ``automated:<ref>``."""
    suffix = f"[{params}]" if params else ""
    refs = {
        compute_test_identifier(file_path, class_name, test_name, params),  # sha256
        f"{file_path}::{class_name or ''}::{test_name}{suffix}",            # canonical input
        f"{file_path}::{test_name}{suffix}",
        f"{file_path}::{test_name}",
    }
    if class_name:
        refs.add(f"{file_path}::{class_name}::{test_name}{suffix}")
        refs.add(f"{class_name}::{test_name}{suffix}")
    return {r.strip() for r in refs}


def _ref_status_map(tests: Iterable) -> dict[str, str]:
    """Map every acceptable test reference → that test's status."""
    out: dict[str, str] = {}
    for t in tests:
        for ref in _candidate_refs(t.file_path, t.class_name, t.test_name, t.params):
            out[ref] = t.status
    return out


def _issue_acs(db: Session, issue: Issue) -> list[AcceptanceCriterion]:
    """Acceptance criteria reachable from an issue (direct section link OR linked spec doc)."""
    doc_ids = [
        row[0]
        for row in db.execute(
            issue_document_table.select().with_only_columns(
                issue_document_table.c.document_id
            ).where(issue_document_table.c.issue_id == issue.id)
        ).all()
    ]
    q = (
        db.query(AcceptanceCriterion)
        .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
    )
    if doc_ids:
        q = q.filter(
            (SpecSection.linked_issue_id == issue.id)
            | (SpecSection.document_id.in_(doc_ids))
        )
    else:
        q = q.filter(SpecSection.linked_issue_id == issue.id)
    return q.all()


def apply_ac_autoflip(
    db: Session,
    issue: Issue,
    tests: Iterable,
    github_run_url: str | None,
) -> list[str]:
    """Flip automated ACs for an issue from its test results. Returns flipped AC ids."""
    if issue is None:
        return []
    ref_status = _ref_status_map(tests)
    if not ref_status:
        return []

    flipped: list[str] = []
    for ac in _issue_acs(db, issue):
        vm = (ac.verification_method or "").strip()
        if not vm.startswith(_AUTOMATED_PREFIX):
            continue
        ref = vm[len(_AUTOMATED_PREFIX):].strip()
        status = ref_status.get(ref)
        if status is None:
            continue  # this run did not exercise the referenced test
        if ac.status == ACStatus.waived:
            continue  # human decision — never override
        if status == "passed":
            ac.status = ACStatus.met
            if github_run_url:
                ac.evidence = github_run_url
            flipped.append(str(ac.id))
        elif status in ("failed", "error"):
            ac.status = ACStatus.not_met
            ac.evidence = None
            flipped.append(str(ac.id))
        # skipped → leave unchanged
    return flipped
