"""Concurrent changes to one issue (core/issue_lock.py, main.py).

Every write to an issue takes the issue's lock first, so two requests changing the same issue run one after
the other and the second sees what the first did. These tests use real, separate database connections
(not the per-test sandbox) because a lock only matters between two of them; they take named advisory locks
and write nothing.

What each endpoint does once it runs second (409 for a second send-back, a stale edit, …) is covered by
that endpoint's own tests; the many-request races against a multi-worker server are exercised by the race
harness described in the PR.
"""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core import issue_lock
from app.core.database import engine
from app.models.issue import Issue


def _key():
    return f"test:{uuid.uuid4()}"


def test_a_second_writer_waits_then_gets_a_clear_409(monkeypatch):
    monkeypatch.setattr(issue_lock, "LOCK_TIMEOUT", "200ms")
    key = _key()
    with Session(engine) as a, Session(engine) as b:
        issue_lock.lock_key_sync(a, key)
        with pytest.raises(HTTPException) as e:
            issue_lock.lock_key_sync(b, key, "#12")
        assert e.value.status_code == 409
        assert e.value.detail == "Someone else is changing #12 right now — try again in a moment"
        a.rollback()                               # the first request finishes …
        issue_lock.lock_key_sync(b, key)           # … and the next one gets the lock
        b.rollback()


def test_waiting_for_the_lock_leaves_the_worker_free():
    """The wait runs off the event loop: the worker keeps serving (here: a ticker) while one request waits,
    so the request holding the lock can always finish — waiting on the loop used to hang the worker."""
    key = _key()

    async def scenario():
        with Session(engine) as a, Session(engine) as b:
            issue_lock.lock_key_sync(a, key)
            ticks = 0

            async def ticker():
                nonlocal ticks
                while True:
                    await asyncio.sleep(0.02)
                    ticks += 1

            t = asyncio.create_task(ticker())
            waiter = asyncio.create_task(issue_lock.lock_key(b, key))
            await asyncio.sleep(0.3)
            assert not waiter.done() and ticks >= 5
            a.rollback()
            await asyncio.wait_for(waiter, 5)
            t.cancel()
            b.rollback()

    asyncio.run(scenario())


def test_the_issue_lock_doesnt_hold_up_comments(db, make_issue):
    """``FOR NO KEY UPDATE``: it queues other writers of the issue, not rows that only point at it."""
    issue = make_issue()
    seen = []

    def grab(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(db.connection(), "before_cursor_execute", grab)
    try:
        locked = issue_lock.lock_row_sync(db, Issue, issue.id, "#1")
    finally:
        event.remove(db.connection(), "before_cursor_execute", grab)
    assert locked is issue
    assert any("FOR NO KEY UPDATE" in s for s in seen) and any("lock_timeout" in s for s in seen)


def _answer(exc):
    from app.main import _sqlalchemy_error_handler
    request = SimpleNamespace(method="POST", url=SimpleNamespace(path="/api/v1/x"))
    return asyncio.run(_sqlalchemy_error_handler(request, exc))


class _PgError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.pgcode = code


@pytest.mark.parametrize("code", ["55P03", "40P01", "40001"])
def test_lock_timeouts_and_deadlocks_answer_409_not_500(code):
    r = _answer(OperationalError("UPDATE issues …", {}, _PgError(code)))
    assert r.status_code == 409 and b"try again" in r.body


def test_a_duplicate_from_a_race_answers_409():
    r = _answer(IntegrityError("INSERT …", {}, _PgError("23505")))
    assert r.status_code == 409 and b"already exists" in r.body


def test_other_database_errors_still_answer_500():
    assert _answer(OperationalError("SELECT 1", {}, _PgError("08006"))).status_code == 500


def test_every_connection_bounds_its_lock_waits():
    with engine.connect() as c:
        assert c.exec_driver_sql("SHOW lock_timeout").scalar() == "15s"


def test_two_phase_saves_from_the_same_stamp_give_one_200_and_one_409():
    """Two admins press Save on the same copy of a track at the same moment. The workspace lock lets one
    through; the other then finds the track changed and is stopped (409 ``track_changed``), so exactly one
    set of phases is saved and nothing is silently overwritten.

    Unlike the tests above this writes — a throwaway user, workspace and track, committed so the two requests
    (each with its own connection) can see them — and removes them again."""
    import threading

    from fastapi.testclient import TestClient

    from app.core.security import get_password_hash
    from app.main import app
    from app.middleware.auth import get_current_user, get_current_user_or_api_key
    from app.models.track import Track
    from app.models.user import User
    from app.models.workspace import Workspace
    from app.services import phases as phases_svc

    tag = uuid.uuid4().hex[:8]
    people = [{"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
              {"key": "review", "label": "Review", "owner": {"kind": "person"}}]
    with Session(engine, expire_on_commit=False) as s:
        user = User(username=f"race_{tag}", email=f"race_{tag}@test.local",
                    password_hash=get_password_hash("password123"), user_type="human")
        s.add(user)
        s.flush()
        ws = Workspace(name=f"Race {tag}", slug=f"race-{tag}", owner_id=user.id)
        s.add(ws)
        s.flush()
        track = phases_svc.create_track(s, ws.id, key="docs", label="Docs", phases=people, is_default=True,
                                        sort=None, parent=None)
        s.commit()
        stamp = phases_svc.track_dict(track)["updated_at"]
        slug, track_id, ws_id, user_id = ws.slug, track.id, ws.id, user.id

    def lists(label):
        return [people[0], {"key": "extra", "label": label, "owner": {"kind": "person"}}, people[1]]

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_or_api_key] = lambda: user
    results, gate = [], threading.Barrier(2)

    def press_save(label):
        client = TestClient(app)
        gate.wait()                                           # both press Save together
        r = client.put(f"/api/v1/workspaces/{slug}/tracks/{track_id}/phases",
                       json={"phases": lists(label), "expected_updated_at": stamp})
        results.append((r.status_code, label, r.json()))

    try:
        threads = [threading.Thread(target=press_save, args=(n,)) for n in ("Alice's phase", "Bob's phase")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(code for code, _, _ in results) == [200, 409], results
        winner = next(label for code, label, _ in results if code == 200)
        loser_body = next(body for code, _, body in results if code == 409)
        assert loser_body["code"] == "track_changed"
        with Session(engine) as s:
            saved = [p.label for p in s.get(Track, track_id).phases]
        assert saved == ["Implement", winner, "Review"]       # exactly one person's phases, whole
        assert [p["label"] for p in loser_body["track"]["phases"]] == saved
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as s:
            s.query(Workspace).filter(Workspace.id == ws_id).delete()   # its tracks and phases go with it
            s.query(User).filter(User.id == user_id).delete()
            s.commit()


def test_two_admins_adding_the_same_feedback_type_give_one_201_and_one_409():
    """Two admins add a feedback type with the same key at the same moment. The workspace's feedback-types
    lock lets one through; the other then finds the key taken and gets a clear 409 — not a 500 from the
    database's unique index — and the workspace ends with exactly one such type (and one set of built-ins,
    stored once).

    Writes a throwaway user and workspace, committed so both requests (each with its own connection) can see
    them, and removes them again."""
    import threading

    from fastapi.testclient import TestClient

    from app.core.security import get_password_hash
    from app.main import app
    from app.middleware.auth import get_current_user, get_current_user_or_api_key
    from app.models.feedback_type import FeedbackType
    from app.models.user import User
    from app.models.workspace import Workspace

    tag = uuid.uuid4().hex[:8]
    with Session(engine, expire_on_commit=False) as s:
        user = User(username=f"race_{tag}", email=f"race_{tag}@test.local",
                    password_hash=get_password_hash("password123"), user_type="human")
        s.add(user)
        s.flush()
        ws = Workspace(name=f"Race {tag}", slug=f"race-{tag}", owner_id=user.id)
        s.add(ws)
        s.commit()
        slug, ws_id, user_id = ws.slug, ws.id, user.id

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_or_api_key] = lambda: user
    results, gate = [], threading.Barrier(2)

    def add(label):
        client = TestClient(app)
        gate.wait()                                           # both press Add together
        r = client.post(f"/api/v1/workspaces/{slug}/feedback-types", json={"key": "legal", "label": label})
        results.append((r.status_code, label, r.json()))

    try:
        threads = [threading.Thread(target=add, args=(n,)) for n in ("Legal (Alice)", "Legal (Bob)")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(code for code, _, _ in results) == [201, 409], results
        winner = next(label for code, label, _ in results if code == 201)
        loser = next(body for code, _, body in results if code == 409)
        # the second admin is told plainly (the lock made it look, find the key taken and say so) — without the
        # lock it would run into the database's unique index and get the generic duplicate message instead
        assert loser["detail"] == "There's already a feedback type with that key", loser
        with Session(engine) as s:
            rows = s.query(FeedbackType).filter(FeedbackType.workspace_id == ws_id).all()
            keys = sorted(r.key for r in rows)
            legal = next(r for r in rows if r.key == "legal")
            assert keys == ["blocker", "legal", "nit", "should"]      # one of each: the built-ins weren't stored twice
            assert legal.label == winner                              # exactly one admin's version, whole
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as s:
            s.query(FeedbackType).filter(FeedbackType.workspace_id == ws_id).delete()
            s.query(Workspace).filter(Workspace.id == ws_id).delete()
            s.query(User).filter(User.id == user_id).delete()
            s.commit()


def test_two_clicks_on_the_spec_change_prompt_give_one_200_and_one_409():
    """A linked spec moves on while a round is open, and two people press the prompt's buttons at the same moment
    — one Start round, one Keep going. The issue lock lets one through; the other then finds the spec already
    re-pinned and is told someone already handled it. So the issue ends with one decision applied whole: either a
    second round (and a re-pinned link) or the same single round (and a re-pinned link) — never both.

    Writes a throwaway user, repository, issue, spec and round, committed so both requests (each with its own
    connection) can see them, and removes them again."""
    import threading

    from fastapi.testclient import TestClient
    from sqlalchemy import and_

    from app.core.security import get_password_hash
    from app.main import app
    from app.middleware.auth import get_current_user, get_current_user_or_api_key
    from app.models.document import Document, DocumentRevision
    from app.models.issue import IssueState
    from app.models.reference import issue_document_table
    from app.models.repository import Repository, RepositoryVisibility
    from app.models.round import Handoff, IssueRound
    from app.models.user import User
    from app.services import rounds

    tag = uuid.uuid4().hex[:8]
    with Session(engine, expire_on_commit=False) as s:
        user = User(username=f"race_{tag}", email=f"race_{tag}@test.local",
                    password_hash=get_password_hash("password123"), user_type="human")
        s.add(user)
        s.flush()
        repo = Repository(owner_id=user.id, name=f"race_{tag}", visibility=RepositoryVisibility.PRIVATE)
        s.add(repo)
        s.flush()
        issue = Issue(repository_id=repo.id, number=1, title="Race", author_id=user.id, state=IssueState.OPEN)
        s.add(issue)
        doc = Document(repository_id=repo.id, title=f"Spec {tag}", author_id=user.id, readiness="agent_ready")
        s.add(doc)
        s.flush()
        revs = []
        for n in (1, 2):
            rev = DocumentRevision(document_id=doc.id, revision_number=n, editor_id=user.id, title=doc.title,
                                   content_json={"type": "doc", "content": []}, content_html="", content_text=f"v{n}")
            s.add(rev)
            s.flush()
            revs.append(rev)
        doc.current_revision_id = revs[1].id          # the spec is at v2 …
        s.execute(issue_document_table.insert().values(issue_id=issue.id, document_id=doc.id,
                                                       linked_revision_id=revs[0].id))   # … the issue was built on v1
        rounds.on_claim(s, issue, repo, user)         # round 1 is open, the user holds its first phase
        s.commit()
        owner_name, repo_name, issue_id, issue_number, repo_id, doc_id, user_id = (
            user.username, repo.name, issue.id, issue.number, repo.id, doc.id, user.id)
        v2 = revs[1].id

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_or_api_key] = lambda: user
    results, gate = [], threading.Barrier(2)

    def press(action):
        client = TestClient(app)
        gate.wait()                                           # both press together
        r = client.post(f"/api/v1/repos/{owner_name}/{repo_name}/issues/{issue_number}/rounds/spec-change",
                        json={"action": action})
        results.append((r.status_code, action, r.json()))

    try:
        threads = [threading.Thread(target=press, args=(a,)) for a in ("start_round", "keep_going")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(code for code, _, _ in results) == [200, 409], results
        winner = next(action for code, action, _ in results if code == 200)
        loser = next(body for code, _, body in results if code == 409)
        assert loser["detail"] == "Someone already handled this spec change", loser
        with Session(engine) as s:
            numbers = [r.number for r in s.query(IssueRound).filter(IssueRound.issue_id == issue_id).order_by(IssueRound.number)]
            pinned = s.execute(issue_document_table.select().where(and_(
                issue_document_table.c.issue_id == issue_id, issue_document_table.c.document_id == doc_id))).first()
            assert pinned.linked_revision_id == v2                      # re-pinned once, to where the spec is now
            assert numbers == ([1, 2] if winner == "start_round" else [1])   # exactly the winner's decision
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as s:
            s.query(Handoff).filter(Handoff.issue_id == issue_id).delete()
            s.query(IssueRound).filter(IssueRound.issue_id == issue_id).delete()
            s.execute(issue_document_table.delete().where(issue_document_table.c.issue_id == issue_id))
            s.query(Document).filter(Document.id == doc_id).update({"current_revision_id": None})
            s.query(DocumentRevision).filter(DocumentRevision.document_id == doc_id).delete()
            s.query(Document).filter(Document.id == doc_id).delete()
            s.query(Issue).filter(Issue.id == issue_id).delete()
            s.query(Repository).filter(Repository.id == repo_id).delete()
            s.query(User).filter(User.id == user_id).delete()
            s.commit()
