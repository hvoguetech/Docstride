"""Memory milestones 2-4 (atlas #259): working-memory plan, lesson→skill, lesson embeddings."""

from __future__ import annotations

import pytest


# ── Milestone 2: RunPlan (working memory) ────────────────────────────────────────

def test_plan_put_get_roundtrip(client, owner, repo, make_issue):
    issue = make_issue()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/plan"
    r = client.put(base, json={"steps": [
        {"text": "read the spec", "status": "done"},
        {"text": "write the endpoint", "status": "doing"},
        {"text": "add tests", "status": "todo"},
    ]})
    assert r.status_code == 200, r.text
    r = client.get(base)
    steps = r.json()["steps"]
    # The working-memory plan is now the issue's journal plan: "todo" is stored as "pending".
    assert [s["status"] for s in steps] == ["done", "doing", "pending"]
    assert steps[1]["text"] == "write the endpoint"


def test_plan_rejects_bad_status(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.put(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/plan",
                   json={"steps": [{"text": "x", "status": "wip"}]})
    assert r.status_code == 422


def test_plan_empty_when_none(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/plan")
    assert r.status_code == 200 and r.json()["steps"] == []


# ── Milestone 3: lesson → skill (procedural promotion) ────────────────────────────

def test_promote_lesson_to_skill(client, db, owner, repo, support_ws):
    from app.models.run_lesson import RunLesson
    from app.models.skill import Skill

    repo.workspace_id = support_ws.id            # skills are workspace-scoped
    lesson = RunLesson(repository_id=repo.id, lesson="Configure tsconfig before building",
                       trigger="when using nextjs", scope_kind="stack", scope_value="nextjs",
                       status="proposed")
    db.add(lesson); db.commit()

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/lessons/{lesson.id}/promote-to-skill",
                    json={"name": "Next.js build setup"})
    assert r.status_code == 201, r.text
    slug = r.json()["skill_slug"]
    skill = db.query(Skill).filter(Skill.workspace_id == support_ws.id, Skill.slug == slug).first()
    assert skill is not None and "tsconfig" in skill.body
    db.refresh(lesson)
    assert lesson.status == "promoted"


def test_promote_to_skill_needs_workspace(client, db, owner, repo):
    from app.models.run_lesson import RunLesson
    repo.workspace_id = None
    lesson = RunLesson(repository_id=repo.id, lesson="x", status="proposed")
    db.add(lesson); db.commit()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/lessons/{lesson.id}/promote-to-skill", json={})
    assert r.status_code == 400 and "workspace" in r.text


# ── Milestone 4: lesson embeddings + relevance recall ─────────────────────────────

def test_embed_lesson_fail_open(db, repo, monkeypatch):
    from app.services import lesson_memory, llm_router
    from app.models.run_lesson import RunLesson
    monkeypatch.setattr(llm_router, "embed", lambda text: None)   # no key → NULL vector
    lesson = RunLesson(repository_id=repo.id, lesson="do X first", status="promoted")
    db.add(lesson); db.flush()
    lesson_memory.embed_lesson(db, lesson)
    assert lesson.content_hash is not None and lesson.embedding is None


def test_relevant_lessons_ranks_promoted(db, repo, monkeypatch):
    from app.services import lesson_memory, llm_router
    from app.models.run_lesson import RunLesson
    vec = [0.1] * 1536
    monkeypatch.setattr(llm_router, "embed", lambda text: list(vec))

    promoted = RunLesson(repository_id=repo.id, lesson="promoted lesson", status="promoted")
    proposed = RunLesson(repository_id=repo.id, lesson="unreviewed", status="proposed")
    db.add_all([promoted, proposed]); db.flush()
    lesson_memory.embed_lesson(db, promoted)     # only the promoted one gets an embedding
    db.flush()

    out = lesson_memory.relevant_lessons(db, repo.id, "some task query", limit=8)
    ids = {l.id for l in out}
    assert promoted.id in ids and proposed.id not in ids


def test_relevant_lessons_empty_without_embeddings(db, repo, monkeypatch):
    from app.services import lesson_memory, llm_router
    monkeypatch.setattr(llm_router, "embed", lambda text: None)
    assert lesson_memory.relevant_lessons(db, repo.id, "q") == []
