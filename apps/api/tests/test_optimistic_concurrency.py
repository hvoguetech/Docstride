"""Optimistic concurrency on issue updates (atlas #347, AC #1).

A PATCH that echoes an `expected_version` is rejected 409 if the issue has moved past it — a stale
write can't silently clobber a concurrent change. Omitting `expected_version` is backward compatible.
"""


def _url(repo, n) -> str:
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{n}"


def test_stale_update_rejected_current_applies(client, db, repo, make_issue):
    issue = make_issue()
    url = _url(repo, issue.number)
    v0 = issue.version                      # 1

    r1 = client.patch(url, json={"title": "T2", "expected_version": v0})
    assert r1.status_code == 200, r1.text
    db.refresh(issue)
    assert issue.title == "T2" and issue.version == v0 + 1

    # A write still based on the old version is rejected, not applied.
    r2 = client.patch(url, json={"title": "T3", "expected_version": v0})
    assert r2.status_code == 409
    db.refresh(issue)
    assert issue.title == "T2"              # unchanged


def test_update_without_expected_version_is_backward_compatible(client, db, repo, make_issue):
    issue = make_issue()
    r = client.patch(_url(repo, issue.number), json={"title": "no-version"})
    assert r.status_code == 200, r.text
    db.refresh(issue)
    assert issue.title == "no-version" and issue.version == 2
