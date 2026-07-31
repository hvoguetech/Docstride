"""Derive AC → implementing-issue attribution from evidence (atlas #361, #1).

An acceptance criterion marked 'met' almost always carries a PR URL as evidence, and
``LinkedPullRequest`` already maps that PR → its issue. That issue is ground truth for
"which issue actually implemented this clause" — often more precise than the section's
linked issue (a PR may resolve a sub-issue that owns only some of the section's ACs).

This proposes attributing an AC to that issue when it differs from the AC's current
effective attribution. It only PROPOSES — a human applies (accountability sits with
humans): applying is done through the same ``linked_issue_id`` write, initiated by a click.
"""

import re

from sqlalchemy.orm import Session

from ..models.document import SpecSection, AcceptanceCriterion
from ..models.linked_pr import LinkedPullRequest
from ..models.issue import Issue
from ..models.repository import Repository

# A PR reference inside free-text evidence: a ``/pull/<n>`` URL (strong signal) or a bare
# ``#<n>`` / ``PR 12`` token (weaker — only trusted when no explicit /pull/ URL is present,
# since #12 can also be an issue number).
_PULL_URL = re.compile(r"/pull/(\d+)", re.IGNORECASE)
_PR_TOKEN = re.compile(r"(?:^|\s)(?:pr\s*#?\s*|#)(\d+)\b", re.IGNORECASE)


def _pr_refs(evidence: str) -> list[tuple[int, str]]:
    """PR numbers referenced in evidence, each tagged with its match strength."""
    urls = [(int(m.group(1)), "pr_url") for m in _PULL_URL.finditer(evidence or "")]
    if urls:
        return urls
    return [(int(m.group(1)), "pr_number") for m in _PR_TOKEN.finditer(evidence or "")]


def suggest_for_document(db: Session, document, repository: Repository) -> list[dict]:
    """Attribution proposals for one document, derived from each AC's PR evidence.

    A proposal is emitted only when the evidence resolves to exactly one issue (unambiguous)
    and that issue differs from the AC's current effective attribution (``ac.linked_issue_id``
    or the section's ``linked_issue_id``). Ambiguous PRs (linked to multiple issues) and
    already-correct ACs are skipped.
    """
    sections = db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    section_by_id = {s.id: s for s in sections}
    if not section_by_id:
        return []

    acs = (
        db.query(AcceptanceCriterion)
        .filter(AcceptanceCriterion.section_id.in_(list(section_by_id.keys())))
        .order_by(AcceptanceCriterion.position)
        .all()
    )

    # Repo's linked PRs indexed by number. A number can map to >1 issue (the unique key is
    # issue+number), so keep a set of candidate issues per number and treat >1 as ambiguous.
    prs = db.query(LinkedPullRequest).filter(LinkedPullRequest.repository_id == repository.id).all()
    issues_by_pr_number: dict = {}
    for p in prs:
        issues_by_pr_number.setdefault(p.github_pr_number, set()).add(p.issue_id)

    issue_cache: dict = {}

    def _issue(issue_id):
        if issue_id not in issue_cache:
            issue_cache[issue_id] = db.get(Issue, issue_id)
        return issue_cache[issue_id]

    suggestions: list[dict] = []
    for ac in acs:
        if not ac.evidence:
            continue
        refs = _pr_refs(ac.evidence)
        if not refs:
            continue
        section = section_by_id.get(ac.section_id)
        current = ac.linked_issue_id or (section.linked_issue_id if section else None)

        for num, strength in refs:
            issue_ids = issues_by_pr_number.get(num)
            if not issue_ids or len(issue_ids) != 1:
                continue  # unknown PR, or ambiguous (resolves multiple issues) → skip
            target = next(iter(issue_ids))
            if target == current:
                break  # evidence already agrees with the attribution — nothing to propose
            iss = _issue(target)
            if iss is None:
                continue
            cur_iss = _issue(current) if current else None
            suggestions.append({
                "ac_id": str(ac.id),
                "ac_ref": ac.ref,
                "ac_description": ac.description,
                "section_id": str(ac.section_id),
                "section_title": section.title if section else None,
                "current_issue_id": str(current) if current else None,
                "current_issue_number": cur_iss.number if cur_iss else None,
                "suggested_issue_id": str(target),
                "suggested_issue_number": iss.number,
                "suggested_issue_title": iss.title,
                "pr_number": num,
                "source": strength,  # "pr_url" (strong) | "pr_number" (weaker)
            })
            break

    return suggestions


def apply_for_document(db: Session, document, repository: Repository, ac_ids: list[str] | None) -> list[dict]:
    """Apply the current proposals for the given ac_ids (or all, when ac_ids is falsy).

    Recomputes proposals server-side and writes ``linked_issue_id`` — the client never
    supplies the target issue, so it can't attribute an AC to an arbitrary issue. Returns
    the applied set. Caller commits.
    """
    wanted = set(ac_ids or [])
    applied: list[dict] = []
    section_ids: list = []
    for s in suggest_for_document(db, document, repository):
        if wanted and s["ac_id"] not in wanted:
            continue
        ac = db.get(AcceptanceCriterion, s["ac_id"])
        if ac is None:
            continue
        ac.linked_issue_id = s["suggested_issue_id"]
        applied.append({
            "ac_id": s["ac_id"],
            "ac_ref": s["ac_ref"],
            "issue_id": s["suggested_issue_id"],
            "issue_number": s["suggested_issue_number"],
        })
    return applied
