"""Release rollup — the shared foundation for release notes AND the compliance/audit view.

Walks the release → issue → (PRs, commits, docs) graph into one structured manifest.
Everything maps to the issue (the hub); a release aggregates its issues, so this flattens
that transitive PR/commit linkage into a per-release view.

- :func:`build_rollup` returns the full structured manifest (JSON-friendly) — the audit view.
- :func:`render_release_notes_markdown` renders a DETERMINISTIC changelog grouped by issue
  type (Features / Fixes / …). Reproducible, so it's a safe audit source of truth; an
  optional LLM pass can polish it into prose without changing the underlying facts.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.linked_commit import LinkedCommit
from ..models.document import Document
from ..models.reference import issue_document_table

# Issue type → changelog section heading (order defines section order in the notes).
_TYPE_SECTIONS = [
    ("feature", "Features"),
    ("bug", "Fixes"),
    ("chore", "Chores"),
    ("epic", "Epics"),
    ("ticket", "Support"),
    ("task", "Other"),
]
_SECTION_FOR = {t: label for t, label in _TYPE_SECTIONS}
_SECTION_ORDER = [label for _, label in _TYPE_SECTIONS]
_OTHER = "Other"


def _pr_dict(pr: LinkedPullRequest) -> dict:
    return {
        "number": pr.github_pr_number, "title": pr.title, "url": pr.github_pr_url,
        "state": pr.state, "ci_status": pr.ci_status, "author": pr.author,
        "branch": pr.branch, "merged_at": str(pr.merged_at) if pr.merged_at else None,
    }


def _commit_dict(c: LinkedCommit) -> dict:
    return {
        "sha": c.commit_sha, "short_sha": (c.commit_sha or "")[:8], "message": c.message,
        "author": c.author, "url": c.commit_url, "pr_number": c.pr_number,
        "committed_at": str(c.committed_at) if c.committed_at else None,
    }


def build_rollup(db: Session, release) -> dict:
    """The full release manifest: each issue with its linked PRs / commits / spec docs,
    plus flat aggregates and a summary. This is the compliance/audit view's data."""
    issues = (
        db.query(Issue)
        .filter(Issue.release_id == release.id)
        .order_by(Issue.number.asc())
        .all()
    )
    issue_rows = []
    flat_prs, flat_commits, seen_pr, seen_commit = [], [], set(), set()

    for issue in issues:
        prs = (db.query(LinkedPullRequest)
               .filter(LinkedPullRequest.issue_id == issue.id)
               .order_by(LinkedPullRequest.github_pr_number.asc()).all())
        commits = (db.query(LinkedCommit)
                   .filter(LinkedCommit.issue_id == issue.id)
                   .order_by(LinkedCommit.created_at.asc()).all())
        docs = (db.query(Document)
                .join(issue_document_table, issue_document_table.c.document_id == Document.id)
                .filter(issue_document_table.c.issue_id == issue.id).all())

        for pr in prs:
            if pr.github_pr_number not in seen_pr:
                seen_pr.add(pr.github_pr_number); flat_prs.append(_pr_dict(pr))
        for c in commits:
            if c.commit_sha not in seen_commit:
                seen_commit.add(c.commit_sha); flat_commits.append(_commit_dict(c))

        issue_rows.append({
            "number": issue.number,
            "title": issue.title,
            "type": issue.type,
            "state": issue.state.value if hasattr(issue.state, "value") else issue.state,
            "author": issue.author.username if issue.author else None,
            "labels": [l.name for l in issue.labels],
            "prs": [_pr_dict(p) for p in prs],
            "commits": [_commit_dict(c) for c in commits],
            "docs": [{"id": str(d.id), "title": d.title} for d in docs],
        })

    return {
        "release": {
            "id": str(release.id), "name": release.name,
            "state": release.state.value if hasattr(release.state, "value") else release.state,
            "target_date": str(release.target_date) if release.target_date else None,
            "released_at": str(release.released_at) if release.released_at else None,
        },
        "issues": issue_rows,
        "pull_requests": flat_prs,
        "commits": flat_commits,
        "summary": {
            "issues": len(issue_rows),
            "pull_requests": len(flat_prs),
            "commits": len(flat_commits),
            "open_issues": sum(1 for i in issue_rows if i["state"] == "open"),
        },
    }


def render_release_notes_markdown(rollup: dict) -> str:
    """Deterministic changelog grouped by issue type (Features / Fixes / …). Each entry is
    an issue with its merged/linked PR references — reproducible from the rollup."""
    rel = rollup["release"]
    lines = [f"# {rel['name']}"]
    meta = []
    if rel.get("released_at"):
        meta.append(f"Released {rel['released_at'][:10]}")
    elif rel.get("target_date"):
        meta.append(f"Target {rel['target_date'][:10]}")
    if meta:
        lines.append(f"_{' · '.join(meta)}_")
    lines.append("")

    # Bucket issues by section (preserving section order); unknown types → Other.
    buckets: dict[str, list] = {}
    for issue in rollup["issues"]:
        section = _SECTION_FOR.get((issue.get("type") or "task"), _OTHER)
        buckets.setdefault(section, []).append(issue)

    ordered_sections = [s for s in _SECTION_ORDER if buckets.get(s)]
    for s in buckets:  # any section not in the canonical order (defensive)
        if s not in ordered_sections:
            ordered_sections.append(s)

    if not rollup["issues"]:
        lines.append("_No issues in this release yet._")

    for section in ordered_sections:
        lines.append(f"### {section}")
        for issue in buckets[section]:
            refs = ", ".join(f"[#{p['number']}]({p['url']})" if p.get("url") else f"#{p['number']}"
                             for p in issue["prs"])
            suffix = f" ({refs})" if refs else ""
            lines.append(f"- {issue['title']} (#{issue['number']}){suffix}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"
