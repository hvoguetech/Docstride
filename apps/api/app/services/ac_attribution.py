"""Derive AC → implementing-issue attribution from evidence (atlas #361, #1).

An acceptance criterion marked 'met' almost always carries a PR URL as evidence, and
``LinkedPullRequest`` already maps that PR → its issue. That issue is ground truth for
"which issue actually implemented this clause" — often more precise than the section's
linked issue (a PR may resolve a sub-issue that owns only some of the section's ACs).

This proposes attributing an AC to that issue when it differs from the AC's current
effective attribution. It only PROPOSES — a human applies (accountability sits with
humans): applying is done through the same ``linked_issue_id`` write, initiated by a click.
"""

import json
import logging
import re

from sqlalchemy.orm import Session

from ..models.document import SpecSection, AcceptanceCriterion
from ..models.linked_pr import LinkedPullRequest
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.reference import issue_document_table
from . import llm_router

logger = logging.getLogger(__name__)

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


_SEMANTIC_SYSTEM = (
    "You map software acceptance criteria to the single issue that implements each one. "
    "You only ever choose from the issue numbers given, and you return strict JSON, nothing else."
)

# Bounds so one call can't blow up the prompt; over these we skip (and log) rather than truncate silently.
_MAX_ACS = 120
_MAX_ISSUES = 60


def _doc_candidate_issues(db: Session, document, repository: Repository) -> list[Issue]:
    """The doc's implementing issues — sections' linked issues ∪ issue↔document links."""
    ids: set = set()
    for (iid,) in db.execute(
        issue_document_table.select().with_only_columns(issue_document_table.c.issue_id)
        .where(issue_document_table.c.document_id == document.id)
    ).all():
        ids.add(iid)
    for (iid,) in db.query(SpecSection.linked_issue_id).filter(
        SpecSection.document_id == document.id, SpecSection.linked_issue_id.isnot(None)
    ).all():
        ids.add(iid)
    if not ids:
        return []
    return db.query(Issue).filter(Issue.id.in_(ids), Issue.repository_id == repository.id).all()


def suggest_semantic(db: Session, document, repository: Repository,
                     api_key: str | None = None, model: str | None = None) -> list[dict]:
    """LLM-assisted attribution proposals for the no-evidence case (atlas #361, #3).

    Matches each acceptance criterion against the doc's candidate implementing issues by
    meaning and proposes the best fit when it differs from the AC's current attribution.
    On-demand and human-confirmed — the caller applies via the per-AC link-issue write, so
    a non-deterministic model never mutates state on its own. Returns [] when the LLM is
    unavailable or the doc is too large to reason over in one shot.
    """
    sections = db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    section_by_id = {s.id: s for s in sections}
    if not section_by_id:
        return []
    acs = (
        db.query(AcceptanceCriterion)
        .filter(AcceptanceCriterion.section_id.in_(list(section_by_id.keys())))
        .filter(AcceptanceCriterion.ref.isnot(None))
        .order_by(AcceptanceCriterion.position)
        .all()
    )
    issues = _doc_candidate_issues(db, document, repository)
    if not acs or len(issues) < 2:
        return []  # nothing to disambiguate: with <2 candidate issues, section inheritance suffices
    if len(acs) > _MAX_ACS or len(issues) > _MAX_ISSUES:
        logger.info("ac_attribution.suggest_semantic: skipping doc %s (acs=%d issues=%d over bounds)",
                    document.id, len(acs), len(issues))
        return []

    issue_by_number = {i.number: i for i in issues}
    issue_lines = "\n".join(f"#{i.number}: {i.title}" for i in issues)
    ac_lines = "\n".join(
        f"{ac.ref} (section \"{section_by_id[ac.section_id].title}\"): {ac.description}" for ac in acs
    )
    user = (
        f"Candidate issues:\n{issue_lines}\n\n"
        f"Acceptance criteria:\n{ac_lines}\n\n"
        "For each acceptance criterion, choose the ONE issue number that best implements it, "
        "or null if none clearly fits. Use only the issue numbers listed above. "
        "Respond as a JSON object mapping the AC ref to the chosen issue number, e.g. "
        '{\"AC-1\": 12, \"AC-2\": null}.'
    )

    raw = llm_router.complete(_SEMANTIC_SYSTEM, user, model=model, api_key=api_key)
    if not raw:
        return []
    try:
        mapping = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
    except (ValueError, json.JSONDecodeError):
        logger.info("ac_attribution.suggest_semantic: unparseable LLM output for doc %s", document.id)
        return []

    suggestions: list[dict] = []
    for ac in acs:
        pick = mapping.get(ac.ref)
        try:
            pick = int(pick)
        except (TypeError, ValueError):
            continue  # null / non-numeric → the model declined
        target = issue_by_number.get(pick)
        if target is None:
            continue  # hallucinated a number not in the candidate list
        section = section_by_id.get(ac.section_id)
        current = ac.linked_issue_id or (section.linked_issue_id if section else None)
        if current == target.id:
            continue  # already attributed there
        cur = db.get(Issue, current) if current else None
        suggestions.append({
            "ac_id": str(ac.id),
            "ac_ref": ac.ref,
            "ac_description": ac.description,
            "section_id": str(ac.section_id),
            "section_title": section.title if section else None,
            "current_issue_id": str(current) if current else None,
            "current_issue_number": cur.number if cur else None,
            "suggested_issue_id": str(target.id),
            "suggested_issue_number": target.number,
            "suggested_issue_title": target.title,
            "pr_number": None,
            "source": "semantic",
        })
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
