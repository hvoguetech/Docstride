"""send_release_notes automation action (atlas #252) — the first release-scoped action.

A rule "when Release Shipped -> Send release notes" fires through the existing engine; the
action generates the deterministic changelog for the release (release_rollup) and posts it to
Slack when configured. Notes are always generated even with no channel, so a rule never
hard-fails.
"""

from app.services.automation_engine import engine
from app.models.release import Release


def _event(rel, repo):
    return {"release": {"id": str(rel.id), "name": rel.name}, "repository": {"id": str(repo.id)}}


def test_generates_notes_for_release(db, repo, make_issue):
    rel = Release(repository_id=repo.id, name="v1.2.0")
    db.add(rel)
    db.flush()
    issue = make_issue()
    issue.release_id = rel.id
    db.flush()

    result = engine.execute_action(
        {"type": "send_release_notes", "params": {}}, _event(rel, repo), db
    )
    # No Slack webhook in tests -> generated but not sent; notes still produced.
    assert result["status"] == "generated_no_channel"
    assert result["release"] == "v1.2.0"
    assert result["chars"] > 0
    assert "preview" in result and result["preview"]


def test_release_scoped_not_issue_scoped(db, repo):
    # Empty release (no issues) still generates a (short) changelog — proves it doesn't
    # depend on an issue in the event payload.
    rel = Release(repository_id=repo.id, name="v0.0.1")
    db.add(rel)
    db.flush()
    result = engine.execute_action({"type": "send_release_notes", "params": {}}, _event(rel, repo), db)
    assert result["status"] == "generated_no_channel"
    assert result["chars"] > 0


def test_missing_release_is_soft_error(db):
    import uuid
    result = engine.execute_action(
        {"type": "send_release_notes", "params": {}},
        {"release": {"id": str(uuid.uuid4())}}, db,
    )
    assert result["status"] == "error"  # never raises; the rule records the miss


def test_action_exposed_in_metadata(client, owner, repo):
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/automations/actions")
    assert r.status_code == 200, r.text
    assert "send_release_notes" in [a["type"] for a in r.json()]
