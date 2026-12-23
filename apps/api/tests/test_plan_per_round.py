"""A plan per round (docs/agent-loop-plan.md, closing the remaining gaps — step 4): when a round ends its plan
is kept on the round (``issue_rounds.plan_snapshot``), the next round starts with only the steps that were not
finished, ``GET /plan`` shows the current round's plan with the earlier rounds' final plans below it, and a
stale ``set_plan`` after a round change is refused.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue_plan import IssuePlanStep
from app.models.round import IssueRound

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"}, "produces": {"artifact": "apk"}},
    {"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
     "produces": {"check": "device_test"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


@pytest.fixture()
def crew(db, make_user, support_ws, ws_repo):
    from app.core.security import generate_api_key, set_user_api_key
    out = {}
    for name, role in (("coder", "developer"), ("builder", "builder"), ("tester", "tester")):
        a = make_user(user_type="agent")
        a.agent_workspace_id, a.agent_definition_key = support_ws.id, role
        set_user_api_key(a, generate_api_key())
        out[name] = a
    db.flush()
    return out


@pytest.fixture()
def mobile(client, support_ws, ws_repo):
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/tracks", json={"key": "mobile", "label": "Mobile", "phases": MOBILE})
    assert r.status_code == 201, r.text
    return r.json()


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _plan(client, repo, issue):
    r = client.get(f"{_iss(repo, issue)}/plan")
    assert r.status_code == 200, r.text
    return r.json()


def _titles(plan):
    return [s["title"] for s in plan["steps"]]


def _statuses(plan):
    return {s["title"]: s["status"] for s in plan["steps"]}


def _put_plan(client, repo, issue, steps, **extra):
    return client.put(f"{_iss(repo, issue)}/plan", json={"steps": steps, **extra})


def _claim_coder(client, repo, issue, crew):
    client.set_user(crew["coder"])
    r = _agent(client, repo, issue, "claim-issue")
    assert r.status_code == 200, r.text


def _through_review(client, repo, issue, crew):
    """The coder (who holds the issue) hands on; builder and tester do their phases; the person has it."""
    assert _agent(client, repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201
    r = _agent(client, repo, issue, "hand-off", note="passed")
    assert r.status_code == 200, r.text


def _send_back(client, repo, issue, owner, reason="Login crashes on Android 14"):
    client.set_user(owner)
    r = client.post(f"{_iss(repo, issue)}/next/send-back", json={"reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def _answer_questions(client, repo, issue):
    qs = client.get(f"{_iss(repo, issue)}/questions").json()
    qs = qs.get("questions", qs) if isinstance(qs, dict) else qs
    for q in qs:
        client.post(f"{_iss(repo, issue)}/questions/{q['id']}/answer", json={"text": "Done"})


def _round(db, issue, number):
    db.expire_all()
    return db.query(IssueRound).filter(IssueRound.issue_id == issue.id, IssueRound.number == number).one()


THREE = [{"title": "Read the auth flow", "status": "done"}, {"title": "Fix the token refresh", "status": "done"},
         {"title": "Add a regression test", "status": "doing"}]


def test_a_round_that_ends_keeps_its_plan_as_a_snapshot(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    assert _put_plan(client, ws_repo, issue, THREE).status_code == 200
    _through_review(client, ws_repo, issue, crew)
    n = _send_back(client, ws_repo, issue, owner)
    snap = _round(db, issue, 1).plan_snapshot
    assert (snap["done"], snap["total"], snap["skipped"]) == (2, 3, 0)
    assert [(s["title"], s["status"]) for s in snap["steps"]] == [
        ("Read the auth flow", "done"), ("Fix the token refresh", "done"), ("Add a regression test", "doing")]
    # the round list says so in one line: "2 of 3 steps"
    assert n["rounds"][0]["number"] == 1 and n["rounds"][0]["plan"] == {"done": 2, "total": 3}


def test_the_next_round_starts_with_only_the_unfinished_steps(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    v1 = _put_plan(client, ws_repo, issue, THREE + [{"title": "Update the changelog", "status": "skipped"}]).json()["version"]
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    plan = _plan(client, ws_repo, issue)
    assert _titles(plan) == ["Add a regression test"]
    assert _statuses(plan) == {"Add a regression test": "pending"}          # "doing" → nobody is doing it yet
    assert plan["version"] > v1                                             # a stale copy now gets a 409
    assert plan["round"]["number"] == 2 and plan["round"]["trigger"] == "send_back"
    assert plan["rollup"] == {"total": 1, "done": 0, "doing": 0, "skipped": 0, "pending": 1}
    step = db.query(IssuePlanStep).filter(IssuePlanStep.issue_id == issue.id).one()
    assert step.round_id == _round(db, issue, 2).id and step.position == 0  # tagged with the new round
    # the finished steps are in round 1's snapshot, not lost
    assert [s["title"] for s in plan["earlier_rounds"][0]["steps"]] == [
        "Read the auth flow", "Fix the token refresh", "Add a regression test", "Update the changelog"]


def test_an_agent_adds_to_round_2s_plan_and_it_is_that_rounds(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, THREE)
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    plan = _plan(client, ws_repo, issue)
    r = _put_plan(client, ws_repo, issue, [{"title": "Add a regression test"}, {"title": "Handle the expired token"}],
                  expected_version=plan["version"])
    assert r.status_code == 200, r.text
    assert _titles(r.json()) == ["Add a regression test", "Handle the expired token"]
    new = db.query(IssuePlanStep).filter(IssuePlanStep.issue_id == issue.id, IssuePlanStep.title == "Handle the expired token").one()
    assert new.round_id == _round(db, issue, 2).id
    assert r.json()["earlier_rounds"][0]["number"] == 1                    # round 1's plan is untouched


def test_accepting_keeps_the_plan_and_takes_a_snapshot(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, THREE)
    _through_review(client, ws_repo, issue, crew)
    client.set_user(owner)
    assert client.patch(_iss(ws_repo, issue), json={"state": "closed"}).status_code == 200
    rnd = _round(db, issue, 1)
    assert rnd.outcome == "accepted" and rnd.plan_snapshot["done"] == 2 and rnd.plan_snapshot["total"] == 3
    plan = _plan(client, ws_repo, issue)
    assert _titles(plan) == ["Read the auth flow", "Fix the token refresh", "Add a regression test"]   # kept as it is
    assert _statuses(plan)["Add a regression test"] == "doing"
    assert plan["round"]["number"] == 1 and plan["earlier_rounds"] == []   # the live plan is round 1's own


def test_a_superseded_round_snapshots_too(client, db, ws_repo, mobile, crew, make_issue, owner):
    from app.services import rounds
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, THREE)
    db.expire_all()
    new = rounds.open_round(db, issue, ws_repo, owner, trigger="spec_change", goal="The spec changed")
    db.flush()
    old = _round(db, issue, 1)
    assert old.outcome == "superseded" and old.plan_snapshot["total"] == 3
    assert new.number == 2
    client.set_user(owner)
    assert _titles(_plan(client, ws_repo, issue)) == ["Add a regression test"]


def test_a_failed_check_round_snapshots_too(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, THREE)
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    r = client.post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "fail", "summary": "Crash on Pixel 8"})
    assert r.status_code == 201 and r.json()["opened_round"] == 2, r.text
    assert _round(db, issue, 1).plan_snapshot["done"] == 2
    client.set_user(owner)
    assert _titles(_plan(client, ws_repo, issue)) == ["Add a regression test"]


def test_earlier_rounds_come_newest_first_and_a_round_without_a_plan_is_left_out(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    # round 1 has a plan; round 2 has none (the agent did not write one); round 3 has a plan
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, [{"title": "Round 1 step", "status": "done"}])
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner, "first reason")
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert _plan(client, ws_repo, issue)["steps"] == []                     # round 2 starts empty: round 1 finished it all
    _answer_questions(client, ws_repo, issue)
    assert _agent(client, ws_repo, issue, "mark-dev-done").status_code == 200
    _send_back(client, ws_repo, issue, owner, "second reason")
    assert _round(db, issue, 2).plan_snapshot is None                       # no plan in round 2 → nothing stored
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    _put_plan(client, ws_repo, issue, [{"title": "Round 3 step"}])
    _answer_questions(client, ws_repo, issue)
    assert _agent(client, ws_repo, issue, "mark-dev-done").status_code == 200
    _send_back(client, ws_repo, issue, owner, "third reason")

    plan = _plan(client, ws_repo, issue)
    assert plan["round"]["number"] == 4
    assert [r["number"] for r in plan["earlier_rounds"]] == [3, 1]          # newest first; round 2 had no plan
    assert plan["earlier_rounds"][0]["steps"][0]["title"] == "Round 3 step"
    assert (plan["earlier_rounds"][1]["done"], plan["earlier_rounds"][1]["total"]) == (1, 1)
    # the rail's one-liner agrees: round 2 shows no plan
    n = client.get(f"{_iss(ws_repo, issue)}/next").json()
    assert {r["number"]: r["plan"] for r in n["rounds"]} == {3: {"done": 0, "total": 1}, 2: None, 1: {"done": 1, "total": 1}}


def test_an_issue_without_a_plan_stores_nothing_and_shows_nothing(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    assert _round(db, issue, 1).plan_snapshot is None
    plan = _plan(client, ws_repo, issue)
    assert plan["steps"] == [] and plan["earlier_rounds"] == [] and plan["version"] == 0   # no carry-over bump either


def test_rounds_that_ended_before_this_change_stay_one_line_summaries(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    old = _round(db, issue, 1)
    old.plan_snapshot = None                                                # as a round closed before 0178 would be
    db.flush()
    client.set_user(owner)
    assert _plan(client, ws_repo, issue)["earlier_rounds"] == []
    n = client.get(f"{_iss(ws_repo, issue)}/next").json()
    assert n["rounds"][0]["number"] == 1 and n["rounds"][0]["plan"] is None and n["rounds"][0]["outcome"] == "sent_back"


def test_a_stale_set_plan_after_a_round_change_is_refused(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    version = _put_plan(client, ws_repo, issue, THREE).json()["version"]
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    r = _put_plan(client, ws_repo, issue, THREE, expected_version=version)   # the copy it read in round 1
    assert r.status_code == 409 and "re-read it" in r.json()["detail"]
    assert _titles(_plan(client, ws_repo, issue)) == ["Add a regression test"]   # round 2's plan is not overwritten


def test_a_plan_saved_just_before_a_send_back_is_in_the_snapshot_and_just_after_it_is_round_2s(client, db, ws_repo, mobile, crew, make_issue, owner):
    """The two orders a send-back and a set_plan can run in (they take the issue lock one after the other).
    Either way the plan is whole: a save before is in round 1's snapshot, a save after belongs to round 2."""
    from app.core import issue_lock  # noqa: F401  (the lock is what serialises them; see test_concurrency)
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, [{"title": "Early step", "status": "done"}])
    # a person's send-back is only possible once handed to review; the coder's last save lands just before it
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201
    assert _agent(client, ws_repo, issue, "hand-off", note="passed").status_code == 200
    _send_back(client, ws_repo, issue, owner)
    assert [s["title"] for s in _round(db, issue, 1).plan_snapshot["steps"]] == ["Early step"]
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    r = _put_plan(client, ws_repo, issue, [{"title": "Late step"}])          # after: belongs to round 2
    assert r.status_code == 200 and _titles(r.json()) == ["Late step"]
    assert [s["title"] for s in _round(db, issue, 1).plan_snapshot["steps"]] == ["Early step"]   # round 1 unchanged
    step = db.query(IssuePlanStep).filter(IssuePlanStep.issue_id == issue.id).one()
    assert step.round_id == _round(db, issue, 2).id


def test_the_plan_route_still_takes_the_issue_lock(client, db, ws_repo, mobile, crew, make_issue, monkeypatch):
    """Both a send-back and a plan save run under the issue lock; this is what makes their order consistent."""
    import app.api.agent_journal as route
    seen = []
    real = route.lock_issue

    async def spy(db_, issue_):
        seen.append(issue_.number)
        return await real(db_, issue_)

    monkeypatch.setattr(route, "lock_issue", spy)
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    assert _put_plan(client, ws_repo, issue, [{"title": "A"}]).status_code == 200
    assert seen == [issue.number]


# ── Comments and progress follow their step into the snapshot ─────────────────────────────────────────────────────
# Step comments point at a step by id (``meta.step_id``). The next round deletes the finished steps, so the round's
# snapshot keeps each step's id: that is how the web shows a comment on a finished step under its round.

def _ids(plan):
    return {s["title"]: s["id"] for s in plan["steps"]}


def _comment_on(client, repo, issue, step_id, body):
    r = client.post(f"{_iss(repo, issue)}/comments", json={"body": body, "step_id": step_id})
    assert r.status_code == 201, r.text
    return r.json()


def test_a_snapshot_keeps_each_steps_id_and_the_plan_view_shows_it(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    live = _ids(_put_plan(client, ws_repo, issue, THREE).json())
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    snap = _round(db, issue, 1).plan_snapshot
    assert {s["title"]: s["id"] for s in snap["steps"]} == live                    # stored with the snapshot
    shown = _plan(client, ws_repo, issue)["earlier_rounds"][0]["steps"]
    assert {s["title"]: s["id"] for s in shown} == live                            # and served, in order
    assert [s["position"] for s in shown] == [1, 2, 3]


def test_a_comment_on_a_finished_step_outlives_the_step_and_can_be_found_in_the_earlier_plan(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    live = _ids(_put_plan(client, ws_repo, issue, THREE).json())
    finished = live["Fix the token refresh"]
    _comment_on(client, ws_repo, issue, finished, "Use the shared refresh helper")
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    plan = _plan(client, ws_repo, issue)
    assert finished not in {s["id"] for s in plan["steps"]}                        # the step left the live plan...
    comments = client.get(f"{_iss(ws_repo, issue)}/comments").json()
    mine = [c for c in comments if c["body"] == "Use the shared refresh helper"]
    assert len(mine) == 1 and mine[0]["meta"]["step_id"] == finished               # ...the comment did not
    old = {s["id"]: s["title"] for s in plan["earlier_rounds"][0]["steps"]}
    assert old[finished] == "Fix the token refresh"                                # and the id still names its step


def test_a_step_that_carries_over_keeps_its_id_so_its_comments_stay_on_the_live_step(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    live = _ids(_put_plan(client, ws_repo, issue, THREE).json())
    carried = live["Add a regression test"]
    _comment_on(client, ws_repo, issue, carried, "Cover Android 14")
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    plan = _plan(client, ws_repo, issue)
    assert _ids(plan) == {"Add a regression test": carried}                        # same step, same id, now round 2's
    assert carried in {s["id"] for s in plan["earlier_rounds"][0]["steps"]}        # and still in round 1's record


def test_a_snapshot_saved_before_ids_were_kept_still_loads_with_no_ids(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _claim_coder(client, ws_repo, issue, crew)
    _put_plan(client, ws_repo, issue, THREE)
    _through_review(client, ws_repo, issue, crew)
    _send_back(client, ws_repo, issue, owner)
    old = _round(db, issue, 1)
    old.plan_snapshot = {"steps": [{"title": s["title"], "detail": None, "status": s["status"]} for s in old.plan_snapshot["steps"]],
                         "done": 2, "total": 3, "skipped": 0, "version": 1}      # exactly what 0178's first release wrote
    db.flush()
    client.set_user(owner)
    shown = _plan(client, ws_repo, issue)["earlier_rounds"][0]["steps"]
    assert [(s["id"], s["title"]) for s in shown] == [
        (None, "Read the auth flow"), (None, "Fix the token refresh"), (None, "Add a regression test")]
