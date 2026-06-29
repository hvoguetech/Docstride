"""Auto-linking of commits/PRs from GitHub webhooks (bead jbg).

Exercises OUR push/pull_request handling: parsing ``#N`` issue refs out of commit
messages and PR titles/bodies and idempotently creating the links. GitHub's own
payloads are constructed inline; signatures are HMAC-signed with the platform
webhook secret (no per-installation config, so the verifier falls back to it)."""

import hashlib
import hmac
import json

import pytest

from app.core.config import settings
from app.models.linked_commit import LinkedCommit
from app.models.linked_pr import LinkedPullRequest

WHSEC = "whsec-autolink"


@pytest.fixture(autouse=True)
def _webhook_secret(monkeypatch):
    # No "installation" in our payloads → verifier uses the platform secret.
    monkeypatch.setattr(settings, "GITHUB_APP_WEBHOOK_SECRET", WHSEC, raising=False)


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(WHSEC.encode(), body, hashlib.sha256).hexdigest()


def _post(client, event: str, payload: dict):
    body = json.dumps(payload).encode()
    return client.post(
        "/api/v1/github/webhooks",
        content=body,
        headers={"X-GitHub-Event": event, "X-Hub-Signature-256": _sign(body)},
    )


def _connect(repo):
    repo.github_owner, repo.github_repo = "acme", "web"


def _push(issue_ref_msg: str, sha="abc1234def", branch="main"):
    return {
        "ref": f"refs/heads/{branch}",
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "commits": [{
            "id": sha,
            "message": issue_ref_msg,
            "url": f"https://github.com/acme/web/commit/{sha}",
            "author": {"username": "dev", "name": "Dev"},
            "timestamp": "2026-06-29T10:00:00Z",
        }],
    }


def test_push_autolinks_commit_to_referenced_issue(client, db, repo, make_issue):
    _connect(repo)
    issue = make_issue()
    resp = _post(client, "push", _push(f"Fix the thing (#{issue.number})"))
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "event": "push", "linked": 1}

    links = db.query(LinkedCommit).filter(LinkedCommit.issue_id == issue.id).all()
    assert len(links) == 1
    assert links[0].commit_sha == "abc1234def"
    assert links[0].author == "dev"
    assert links[0].branch == "main"


def test_push_autolink_is_idempotent(client, db, repo, make_issue):
    _connect(repo)
    issue = make_issue()
    msg = f"Implement #{issue.number}"
    assert _post(client, "push", _push(msg)).json()["linked"] == 1
    # Replay the same push: refreshes metadata, creates no new row.
    assert _post(client, "push", _push(msg)).json()["linked"] == 0
    assert db.query(LinkedCommit).filter(LinkedCommit.issue_id == issue.id).count() == 1


def test_push_ignores_refs_to_nonexistent_issues(client, db, repo, make_issue):
    _connect(repo)
    make_issue()  # exists, but we reference a different number
    resp = _post(client, "push", _push("Touch up docs (#999999)"))
    assert resp.json()["linked"] == 0
    assert db.query(LinkedCommit).count() == 0


def test_push_no_issue_ref_links_nothing(client, db, repo, make_issue):
    _connect(repo)
    make_issue()
    resp = _post(client, "push", _push("plain commit, no ref"))
    assert resp.json()["linked"] == 0
    assert db.query(LinkedCommit).count() == 0


def test_push_unknown_repo_is_noop(client, db, make_issue):
    # repo.github_owner/repo left unset → no repository resolves.
    resp = _post(client, "push", _push("#1 anything"))
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "matched": 0}


def test_pull_request_autolinks_from_title(client, db, repo, make_issue):
    _connect(repo)
    issue = make_issue()
    payload = {
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "pull_request": {
            "number": 7,
            "title": f"Add feature (closes #{issue.number})",
            "state": "open",
            "html_url": "https://github.com/acme/web/pull/7",
            "head": {"ref": "feat/x"},
            "user": {"login": "dev"},
            "body": "implements the thing",
        },
    }
    resp = _post(client, "pull_request", payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["linked"] == 1

    pr = db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == issue.id).one()
    assert pr.github_pr_number == 7
    assert pr.branch == "feat/x"
    assert pr.state == "open"


def test_pull_request_autolink_from_body_and_idempotent(client, db, repo, make_issue):
    _connect(repo)
    issue = make_issue()
    payload = {
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "pull_request": {
            "number": 9,
            "title": "No ref in title",
            "state": "open",
            "html_url": "https://github.com/acme/web/pull/9",
            "head": {"ref": "feat/y"},
            "user": {"login": "dev"},
            "body": f"This PR resolves #{issue.number} finally.",
        },
    }
    assert _post(client, "pull_request", payload).json()["linked"] == 1
    # Replay: refreshes, no duplicate.
    second = _post(client, "pull_request", payload).json()
    assert second["linked"] == 0
    assert db.query(LinkedPullRequest).filter(
        LinkedPullRequest.issue_id == issue.id).count() == 1
