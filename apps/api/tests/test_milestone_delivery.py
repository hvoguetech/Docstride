"""Milestone as the delivery unit — artifacts released against a milestone + a fixed-issue rollup.

A milestone (optionally under a release) ties together the issues fixed and the artifacts shipped,
so 'which issues were fixed in this build' is a single rollup. Artifacts reuse the polymorphic
``Artifact.owner_type`` ('milestone') — no schema change."""

from __future__ import annotations

from app.models.issue import Milestone, IssueState
from app.models.artifact import Artifact
from app.models.file import FileAsset


def _milestone(db, repo, *, release_id=None, title="M1") -> Milestone:
    m = Milestone(repository_id=repo.id, title=title, release_id=release_id)
    db.add(m); db.commit(); db.refresh(m)
    return m


def _assets_url(owner, repo, mid):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones/{mid}/assets"


def test_milestone_asset_init_creates_milestone_owned_artifact(client, db, repo, owner):
    m = _milestone(db, repo)
    r = client.post(_assets_url(owner, repo, m.id),
                    json={"name": "app-release.apk", "content_type": "application/vnd.android.package-archive",
                          "size_bytes": 123, "kind": "apk", "platform": "android"})
    assert r.status_code == 200, r.text
    art_id = r.json()["artifact_id"]
    art = db.query(Artifact).filter(Artifact.id == art_id).first()
    assert art is not None and art.owner_type == "milestone" and str(art.owner_id) == str(m.id)


def test_milestone_rollup_reports_fixed_issues_and_artifacts(client, db, repo, owner, make_issue):
    m = _milestone(db, repo, title="Release 1.0")
    fixed = make_issue(state=IssueState.CLOSED)
    open_ = make_issue(state=IssueState.OPEN)
    fixed.milestone_id = m.id
    open_.milestone_id = m.id
    db.commit()

    # a shipped artifact against the milestone
    fa = FileAsset(repository_id=repo.id, folder_id=None, name="app.apk", uploader_id=owner.id)
    db.add(fa); db.flush()
    db.add(Artifact(repository_id=repo.id, file_asset_id=fa.id, owner_type="milestone", owner_id=m.id,
                    kind="apk", platform="android", upload_state="ready", created_by_id=owner.id))
    db.commit()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones/{m.id}/rollup")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["issue_count"] == 2 and body["fixed_count"] == 1
    states = {i["number"]: i["state"] for i in body["issues"]}
    assert states[fixed.number] == "closed" and states[open_.number] == "open"
    assert len(body["artifacts"]) == 1 and body["artifacts"][0]["kind"] == "apk"
    assert body["milestone"]["title"] == "Release 1.0"


def test_attach_issue_to_milestone_via_patch(client, db, repo, owner, make_issue):
    # the path the attach_issue_to_milestone MCP tool uses: PATCH the issue with milestone_id
    m = _milestone(db, repo)
    iss = make_issue(state=IssueState.CLOSED)
    r = client.patch(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{iss.number}",
                     json={"milestone_id": str(m.id)})
    assert r.status_code == 200, r.text
    roll = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones/{m.id}/rollup").json()
    assert roll["issue_count"] == 1 and roll["fixed_count"] == 1


def test_milestone_asset_404_for_unknown_milestone(client, repo, owner):
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones/"
                   "00000000-0000-0000-0000-000000000000/rollup")
    assert r.status_code == 404


def test_create_milestone_with_release_id(client, db, repo, owner):
    # the existing repo milestones endpoint accepts release_id → milestone lives under a release
    from app.models.release import Release
    rel = Release(repository_id=repo.id, name="v1.0")
    db.add(rel); db.commit(); db.refresh(rel)
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/issues/milestones",
                    json={"title": "Sprint 1", "release_id": str(rel.id)})
    assert r.status_code == 201, r.text
    assert str(r.json()["release_id"]) == str(rel.id)
