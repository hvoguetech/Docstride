"""Workspace skills: CRUD, repo-scoped agent reads, accountability gates, bundle guard."""

import uuid
import pytest

from app.models.workspace import Workspace
from app.models.skill import Skill, render_skill_md


@pytest.fixture()
def ws_repo(db, repo, owner):
    """Attach the repo to a workspace owned by `owner`."""
    ws = Workspace(name="WS Skills", slug=f"ws-sk-{uuid.uuid4().hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    return ws


def _create(client, slug, **over):
    body = {"name": "Deploy to Railway", "description": "Use when deploying a service to Railway.",
            "body": "## Steps\n1. railway up", **over}
    return client.post(f"/api/v1/workspaces/{slug}/skills", json=body)


def test_owner_creates_and_lists_skill(client, ws_repo):
    r = _create(client, ws_repo.slug)
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == "deploy-to-railway"
    assert r.json()["version"] == 1
    lst = client.get(f"/api/v1/workspaces/{ws_repo.slug}/skills")
    assert lst.status_code == 200
    assert any(s["slug"] == "deploy-to-railway" for s in lst.json())


def test_repo_scoped_read_for_agents(client, repo, ws_repo, owner):
    _create(client, ws_repo.slug)
    o, rp = owner.username, repo.name
    # list (summaries, no body)
    lst = client.get(f"/api/v1/repos/{o}/{rp}/skills")
    assert lst.status_code == 200, lst.text
    assert any(s["slug"] == "deploy-to-railway" for s in lst.json())
    assert "body" not in lst.json()[0]
    # detail (full body)
    det = client.get(f"/api/v1/repos/{o}/{rp}/skills/deploy-to-railway")
    assert det.status_code == 200
    assert det.json()["body"].startswith("## Steps")


def test_inactive_skill_hidden_from_repo_read(client, repo, ws_repo, owner):
    _create(client, ws_repo.slug, is_active=False)
    o, rp = owner.username, repo.name
    assert client.get(f"/api/v1/repos/{o}/{rp}/skills").json() == []
    assert client.get(f"/api/v1/repos/{o}/{rp}/skills/deploy-to-railway").status_code == 404


def test_agent_cannot_manage(client, agent_user, ws_repo):
    client.set_user(agent_user)
    assert _create(client, ws_repo.slug).status_code == 403


def test_update_bumps_version(client, ws_repo):
    _create(client, ws_repo.slug)
    u = client.patch(f"/api/v1/workspaces/{ws_repo.slug}/skills/deploy-to-railway",
                     json={"body": "## Steps\n1. railway up --service api"})
    assert u.status_code == 200, u.text
    assert u.json()["version"] == 2
    assert u.json()["body"].endswith("--service api")


def test_duplicate_slug_conflict(client, ws_repo):
    _create(client, ws_repo.slug)
    assert _create(client, ws_repo.slug).status_code == 409


def test_delete_skill(client, db, ws_repo):
    _create(client, ws_repo.slug)
    d = client.delete(f"/api/v1/workspaces/{ws_repo.slug}/skills/deploy-to-railway")
    assert d.status_code == 204
    assert db.query(Skill).filter(Skill.workspace_id == ws_repo.id).count() == 0


def test_bundle_requires_storage(client, ws_repo):
    _create(client, ws_repo.slug)
    # No S3 configured on this workspace → publish is a clean 422, not a 500.
    r = client.post(f"/api/v1/workspaces/{ws_repo.slug}/skills/bundle")
    assert r.status_code == 422
    # GET bundle reports the contract key + storage_configured=false (no url).
    g = client.get(f"/api/v1/workspaces/{ws_repo.slug}/skills/bundle")
    assert g.status_code == 200
    assert g.json()["storage_configured"] is False
    assert g.json()["key"] == f"workspaces/{ws_repo.id}/skills.tar.gz"
    assert g.json()["skill_count"] == 1
    assert g.json()["download_url"] is None


def test_build_skills_tar_layout():
    """The tarball root entries must be '<slug>/SKILL.md' so it extracts into ~/.claude/skills."""
    import io, gzip, tarfile
    from app.api.skills import _build_skills_tar
    from app.models.skill import Skill
    blob = _build_skills_tar([
        Skill(slug="deploy", name="Deploy", description="when deploying", body="## Steps"),
    ])
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(blob))) as t:
        names = t.getnames()
    assert names == ["deploy/SKILL.md"]


def test_install_default_skills(client, db, ws_repo):
    from app.services.must_have_skills import MUST_HAVE_SKILLS
    r = client.post(f"/api/v1/workspaces/{ws_repo.slug}/skills/install-defaults")
    assert r.status_code == 200, r.text
    assert r.json() == {"created": len(MUST_HAVE_SKILLS), "updated": 0, "total": len(MUST_HAVE_SKILLS)}
    # installed + active + agent-readable via the repo route
    lst = client.get(f"/api/v1/workspaces/{ws_repo.slug}/skills").json()
    slugs = {s["slug"] for s in lst}
    assert {"ros-agent-loop", "ros-accountability", "ros-specs-and-acceptance-criteria"} <= slugs
    # idempotent re-run
    r2 = client.post(f"/api/v1/workspaces/{ws_repo.slug}/skills/install-defaults")
    assert r2.json()["created"] == 0 and r2.json()["updated"] == 0


def test_install_defaults_agent_forbidden(client, agent_user, ws_repo):
    client.set_user(agent_user)
    assert client.post(f"/api/v1/workspaces/{ws_repo.slug}/skills/install-defaults").status_code == 403


def test_new_workspace_auto_installs_default_skills(client):
    """Creating a workspace seeds the must-have skills automatically (agent-ready from day 1)."""
    from app.services.must_have_skills import MUST_HAVE_SKILLS
    slug = f"ws-auto-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/workspaces", json={"name": f"Auto {slug}", "slug": slug})
    assert r.status_code == 201, r.text
    lst = client.get(f"/api/v1/workspaces/{slug}/skills").json()
    slugs = {s["slug"] for s in lst}
    assert {s["slug"] for s in MUST_HAVE_SKILLS} <= slugs
    # re-running the explicit installer is a no-op (already seeded on create)
    summary = client.post(f"/api/v1/workspaces/{slug}/skills/install-defaults").json()
    assert summary["created"] == 0 and summary["updated"] == 0


def test_render_skill_md():
    md = render_skill_md("Deploy", "Use when deploying", "## Steps\n1. go")
    assert md.startswith("---\nname: \"Deploy\"\n")
    assert 'description: "Use when deploying"' in md
    assert md.rstrip().endswith("1. go")


def test_handoff_guidance_includes_verify_step():
    """atlas #146 (Dev Done model): an agent's terminal step is the hand-off
    (mark_dev_done), not a close — and the same #145 guardrail applies: agents must VERIFY
    the hand-off took effect (status=dev_done + lock released) rather than trust the return
    value. Closing is a human RELEASE action, so agents must NOT be told to close."""
    from app.services.must_have_skills import MUST_HAVE_SKILLS

    loop = next(s for s in MUST_HAVE_SKILLS if s["slug"] == "ros-agent-loop")
    body = loop["body"]
    assert "mark_dev_done" in body
    assert "get_issue" in body
    assert "verify" in body.lower()
    assert 'status == "dev_done"' in body
    assert "is_locked" in body
    # Agents hand off; they do not close.
    assert "close_work" not in body
