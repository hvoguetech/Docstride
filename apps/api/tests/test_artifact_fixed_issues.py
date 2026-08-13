"""Artifact ↔ fixed-issues snapshot — one build records exactly which issues it shipped as fixed.

Lets the milestone be the build unit (one APK for many issues) while still answering 'which issues
are in this APK', captured at complete-time so it survives later issue changes."""

from __future__ import annotations

from app.api.artifacts import _snapshot_fixed_issues, _serialize
from app.models.issue import Milestone, IssueState
from app.models.artifact import Artifact, ArtifactFixedIssue
from app.models.file import FileAsset


def _milestone(db, repo, title="M1") -> Milestone:
    m = Milestone(repository_id=repo.id, title=title)
    db.add(m); db.commit(); db.refresh(m)
    return m


def _milestone_artifact(db, repo, owner, m) -> Artifact:
    fa = FileAsset(repository_id=repo.id, folder_id=None, name="app.apk", uploader_id=owner.id)
    db.add(fa); db.flush()
    a = Artifact(repository_id=repo.id, file_asset_id=fa.id, owner_type="milestone", owner_id=m.id,
                 kind="apk", platform="android", upload_state="ready", created_by_id=owner.id)
    db.add(a); db.commit(); db.refresh(a)
    return a


def test_snapshot_records_milestone_closed_issues(db, repo, owner, make_issue):
    m = _milestone(db, repo)
    fixed_a = make_issue(state=IssueState.CLOSED)
    fixed_b = make_issue(state=IssueState.CLOSED)
    still_open = make_issue(state=IssueState.OPEN)
    for i in (fixed_a, fixed_b, still_open):
        i.milestone_id = m.id
    db.commit()

    art = _milestone_artifact(db, repo, owner, m)
    _snapshot_fixed_issues(db, art); db.commit()

    linked = {r.issue_id for r in db.query(ArtifactFixedIssue).filter(ArtifactFixedIssue.artifact_id == art.id)}
    assert linked == {fixed_a.id, fixed_b.id}          # only the CLOSED milestone issues

    ser = _serialize(art, db)
    assert ser["fixed_count"] == 2
    assert {r["number"] for r in ser["fixed_issues"]} == {fixed_a.number, fixed_b.number}
    assert all(r["state"] == "closed" for r in ser["fixed_issues"])


def test_snapshot_is_idempotent(db, repo, owner, make_issue):
    m = _milestone(db, repo)
    iss = make_issue(state=IssueState.CLOSED); iss.milestone_id = m.id; db.commit()
    art = _milestone_artifact(db, repo, owner, m)
    _snapshot_fixed_issues(db, art); db.commit()
    _snapshot_fixed_issues(db, art); db.commit()       # second call must not duplicate
    assert db.query(ArtifactFixedIssue).filter(ArtifactFixedIssue.artifact_id == art.id).count() == 1


def test_snapshot_empty_when_no_closed_issues(db, repo, owner, make_issue):
    m = _milestone(db, repo)
    iss = make_issue(state=IssueState.OPEN); iss.milestone_id = m.id; db.commit()
    art = _milestone_artifact(db, repo, owner, m)
    _snapshot_fixed_issues(db, art); db.commit()
    assert _serialize(art, db)["fixed_count"] == 0


def test_milestone_assets_endpoint_exposes_fixed_issues(client, db, repo, owner, make_issue):
    m = _milestone(db, repo)
    fixed = make_issue(state=IssueState.CLOSED); fixed.milestone_id = m.id; db.commit()
    art = _milestone_artifact(db, repo, owner, m)
    _snapshot_fixed_issues(db, art); db.commit()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones/{m.id}/assets")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body) == 1 and body[0]["fixed_count"] == 1
    assert body[0]["fixed_issues"][0]["number"] == fixed.number
