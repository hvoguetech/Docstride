"""Server-side board-status filter on the issues list (dev_done review queue).

`GET /repos/{o}/{r}/issues?status=dev_done` returns only issues with that board status —
orthogonal to `state` (dev_done issues stay open). Previously the dashboard filtered
dev_done client-side; this makes it queryable server-side (API + MCP). Runs against the
shared dev Postgres via the client/db fixtures (skips when Postgres is unreachable).
"""
from __future__ import annotations


def _base(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues"


def test_status_filter_returns_only_matching_status(client, owner, repo, make_issue, db):
    base = _base(owner, repo)
    done = make_issue()
    done.status = "dev_done"
    other = make_issue()            # default status "open"
    db.flush()

    # status=dev_done → only the dev_done issue.
    body = client.get(base, params={"status": "dev_done"}).json()
    assert {i["number"] for i in body["issues"]} == {done.number}
    assert body["total"] == 1

    # No status filter → both issues present.
    all_nums = {i["number"] for i in client.get(base).json()["issues"]}
    assert {done.number, other.number} <= all_nums

    # Orthogonal to state: state=open + status=dev_done still returns the (open) dev_done issue.
    open_done = client.get(base, params={"state": "open", "status": "dev_done"}).json()
    assert {i["number"] for i in open_done["issues"]} == {done.number}
