"""Tests for the CI/CD quality-gate ingest (c6g.3, plan §6).

Covers HMAC auth, idempotency on (github_run_id, job), strict test-case identity,
PR ci_status mirroring, and the per-repo secret-provisioning endpoint.
"""

import hmac
import hashlib
import json

import pytest

# Aliased so pytest does not try to collect the ORM classes as test classes.
from app.models.ci import CIRun, TestCase as TestCaseModel, TestResult as TestResultModel
from app.models.linked_pr import LinkedPullRequest


def _sign(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _payload(issue_number: int, **over):
    body = {
        "scope": "issue",
        "repository": over.pop("repository", "OWNER/REPO"),
        "issue_number": issue_number,
        "commit_sha": "abc123",
        "branch": "feat",
        "pr_number": 88,
        "github_run_id": "GH-1",
        "github_run_url": "http://run/1",
        "workflow": "ci",
        "job": "test",
        "stages": [
            {"name": "BUILD", "status": "passed"},
            {"name": "UNIT_TEST", "status": "failed"},
        ],
        "tests": [
            {"file_path": "tests/test_a.py", "class_name": "TestA",
             "test_name": "test_ok", "status": "passed", "duration_ms": 5},
            {"file_path": "tests/test_a.py", "class_name": "TestA",
             "test_name": "test_bad", "params": "x=1", "status": "failed",
             "retries": 2, "failure_type": "AssertionError", "failure_message": "boom"},
        ],
    }
    body.update(over)
    return body


@pytest.fixture()
def provisioned(db, repo, owner):
    """Repo with an ingest secret set and an issue+linked PR, plus the slug."""
    repo.ci_ingest_secret = "cis_testsecret"
    db.flush()
    from app.models.issue import Issue
    issue = Issue(repository_id=repo.id, number=142, title="t", author_id=owner.id)
    db.add(issue)
    db.flush()
    pr = LinkedPullRequest(issue_id=issue.id, repository_id=repo.id, github_pr_number=88,
                           github_pr_url="http://x", title="pr", state="open")
    db.add(pr)
    db.flush()
    slug = f"{owner.username}/{repo.name}"
    return {"slug": slug, "issue": issue, "secret": repo.ci_ingest_secret, "repo": repo}


def test_ingest_persists_dedupes_and_mirrors_pr(client, db, provisioned):
    body = _payload(142, repository=provisioned["slug"])
    raw = json.dumps(body).encode()
    resp = client.post("/api/v1/ci/runs", content=raw,
                       headers={"X-CI-Signature": _sign(provisioned["secret"], raw)})
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["stages_ingested"] == 2
    assert summary["test_cases_created"] == 2
    assert summary["test_results_recorded"] == 2
    assert summary["idempotent_replay"] is False

    assert db.query(CIRun).filter(CIRun.repository_id == provisioned["repo"].id).count() == 2
    assert db.query(TestCaseModel).count() == 2
    assert db.query(TestResultModel).count() == 2
    # PR ci_status mirrors the job aggregate (a failed stage ⇒ failed).
    pr = db.query(LinkedPullRequest).filter(LinkedPullRequest.github_pr_number == 88).first()
    assert pr.ci_status == "failed"


def test_ingest_is_idempotent_on_replay(client, db, provisioned):
    body = _payload(142, repository=provisioned["slug"])
    raw = json.dumps(body).encode()
    headers = {"X-CI-Signature": _sign(provisioned["secret"], raw)}
    client.post("/api/v1/ci/runs", content=raw, headers=headers)
    resp2 = client.post("/api/v1/ci/runs", content=raw, headers=headers)
    assert resp2.status_code == 200
    assert resp2.json()["idempotent_replay"] is True
    # No duplicates: still 2 runs / 2 cases / 2 results.
    assert db.query(CIRun).filter(CIRun.repository_id == provisioned["repo"].id).count() == 2
    assert db.query(TestCaseModel).count() == 2
    assert db.query(TestResultModel).count() == 2


def test_ingest_rejects_bad_signature(client, provisioned):
    raw = json.dumps(_payload(142, repository=provisioned["slug"])).encode()
    resp = client.post("/api/v1/ci/runs", content=raw,
                       headers={"X-CI-Signature": "sha256=deadbeef"})
    assert resp.status_code == 401


def test_ingest_rejects_missing_signature(client, provisioned):
    raw = json.dumps(_payload(142, repository=provisioned["slug"])).encode()
    resp = client.post("/api/v1/ci/runs", content=raw)
    assert resp.status_code == 401


def test_ingest_unprovisioned_repo_is_forbidden(client, db, repo, owner):
    repo.ci_ingest_secret = None
    db.flush()
    from app.models.issue import Issue
    db.add(Issue(repository_id=repo.id, number=5, title="t", author_id=owner.id))
    db.flush()
    raw = json.dumps(_payload(5, repository=f"{owner.username}/{repo.name}")).encode()
    resp = client.post("/api/v1/ci/runs", content=raw,
                       headers={"X-CI-Signature": "sha256=whatever"})
    assert resp.status_code == 403


def test_ingest_unknown_issue_returns_422(client, provisioned):
    body = _payload(9999, repository=provisioned["slug"])
    raw = json.dumps(body).encode()
    resp = client.post("/api/v1/ci/runs", content=raw,
                       headers={"X-CI-Signature": _sign(provisioned["secret"], raw)})
    assert resp.status_code == 422


def test_strict_identity_renamed_test_is_new_case(client, db, provisioned):
    secret, slug = provisioned["secret"], provisioned["slug"]
    body = _payload(142, repository=slug)
    raw = json.dumps(body).encode()
    client.post("/api/v1/ci/runs", content=raw, headers={"X-CI-Signature": _sign(secret, raw)})
    n_before = db.query(TestCaseModel).count()

    # Move test_ok to a different file → strictly a new identity (plan §4.2).
    body2 = _payload(142, repository=slug)
    body2["github_run_id"] = "GH-2"  # different run so it is not a replay
    body2["tests"][0]["file_path"] = "tests/renamed_a.py"
    raw2 = json.dumps(body2).encode()
    client.post("/api/v1/ci/runs", content=raw2, headers={"X-CI-Signature": _sign(secret, raw2)})

    # The moved test added one new case (the unchanged failing test deduped).
    assert db.query(TestCaseModel).count() == n_before + 1


def test_generate_secret_then_ingest(client, db, repo, owner):
    """The owner provisions a secret via the admin endpoint, then a signed ingest works."""
    from app.models.issue import Issue
    db.add(Issue(repository_id=repo.id, number=7, title="t", author_id=owner.id))
    db.flush()
    slug = f"{owner.username}/{repo.name}"

    gen = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/ci/secret")
    assert gen.status_code == 200, gen.text
    secret = gen.json()["ci_ingest_secret"]
    assert secret.startswith("cis_")

    body = _payload(7, repository=slug)
    raw = json.dumps(body).encode()
    resp = client.post("/api/v1/ci/runs", content=raw,
                       headers={"X-CI-Signature": _sign(secret, raw)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["stages_ingested"] == 2
