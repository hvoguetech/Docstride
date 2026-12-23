"""The spec-change prompt (docs/agent-loop-plan.md, closing the remaining gaps — step 5): while a round is open
and a linked spec moves on, Next up asks the accountable person "The spec changed (v1 to v2): start round 2?"
with **Start round 2** and **Keep going**. Starting a round closes the open one as replaced and opens the next
against the new version; keeping going only moves the pin. People decide, agents follow (403 for an agent), and
both buttons run under the issue lock, so the second of two clicks finds nothing left to decide.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.document import DocumentRevision
from app.models.issue import IssueState
from app.models.reference import issue_document_table
from app.models.round import Handoff, IssueRound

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


def _bump(db, doc, number: int) -> DocumentRevision:
    """Publish a new revision of ``doc`` and make it the live one."""
    rev = DocumentRevision(document_id=doc.id, revision_number=number, editor_id=doc.author_id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="", content_text=f"v{number}")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def _link(client, repo, issue, doc):
    r = client.post(f"{_iss(repo, issue)}/documents/{doc.id}")
    assert r.status_code == 200, r.text


def _next(client, repo, issue):
    r = client.get(f"{_iss(repo, issue)}/next")
    assert r.status_code == 200, r.text
    return r.json()


def _line(view):
    return next((l for l in view["ledger"] if l["kind"] == "spec_change"), None)


def _decide(client, repo, issue, action):
    return client.post(f"{_iss(repo, issue)}/rounds/spec-change", json={"action": action})


def _rounds(db, issue):
    db.expire_all()
    return db.query(IssueRound).filter(IssueRound.issue_id == issue.id).order_by(IssueRound.number).all()


def _pinned(db, issue, doc):
    db.expire_all()
    row = db.execute(issue_document_table.select().where(issue_document_table.c.issue_id == issue.id,
                                                          issue_document_table.c.document_id == doc.id)).first()
    return db.get(DocumentRevision, row.linked_revision_id).revision_number


@pytest.fixture()
def building(client, db, ws_repo, mobile, crew, make_issue, make_spec_doc, owner):
    """An issue with a spec linked at v1, round 1 open, and the coder agent holding Implement."""
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    _link(client, ws_repo, issue, doc)
    client.set_user(crew["coder"])
    r = _agent(client, ws_repo, issue, "claim-issue")
    assert r.status_code == 200, r.text
    client.set_user(owner)
    return issue, doc


def _through_review(client, repo, issue, crew, owner):
    client.set_user(crew["coder"])
    assert _agent(client, repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201   # Device test produces a passing check
    r = _agent(client, repo, issue, "hand-off", note="passed")
    assert r.status_code == 200, r.text
    client.set_user(owner)


# ── the line ───────────────────────────────────────────────────────────────────────────


def test_the_line_shows_only_with_an_open_round_and_a_spec_that_moved(client, db, ws_repo, building, owner):
    issue, doc = building
    assert _line(_next(client, ws_repo, issue)) is None                     # spec unchanged
    _bump(db, doc, 2)
    line = _line(_next(client, ws_repo, issue))
    assert line is not None
    assert line["title"] == f"The spec changed ({doc.title} v1 to v2): start round 2?"
    assert [(a["key"], a["label"]) for a in line["actions"]] == [("start_round", "Start round 2"), ("keep_going", "Keep going")]
    assert "Round 1 was built against the old version" in line["detail"]


def test_the_line_is_the_accountable_persons(client, db, ws_repo, building, owner, make_user):
    issue, doc = building
    _bump(db, doc, 2)
    assert _line(_next(client, ws_repo, issue))["owner"] == {"kind": "you", "username": owner.username}   # the author is accountable
    client.set_user(make_user())
    assert _line(_next(client, ws_repo, issue))["owner"] == {"kind": "person", "username": owner.username}


def test_no_line_without_an_open_round_or_on_a_closed_issue(client, db, ws_repo, mobile, crew, make_issue, make_spec_doc, owner, building):
    # never picked up: no round, so nothing to restart
    fresh = make_issue()
    spec = make_spec_doc(readiness="agent_ready", is_locked=True)
    _link(client, ws_repo, fresh, spec)
    _bump(db, spec, 2)
    assert _line(_next(client, ws_repo, fresh)) is None
    # closed after the spec moved: the round was accepted, nothing is open
    issue, doc = building
    _bump(db, doc, 2)
    assert _line(_next(client, ws_repo, issue)) is not None
    issue.state = IssueState.CLOSED
    db.flush()
    assert _line(_next(client, ws_repo, issue)) is None


def test_agents_see_the_line_as_a_decision_waiting_on_a_person(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    _bump(db, doc, 2)
    client.set_user(crew["coder"])
    line = _line(_next(client, ws_repo, issue))
    assert line is not None and line["owner"]["kind"] == "person" and line["owner"]["username"] == owner.username


# ── Start round ────────────────────────────────────────────────────────────────────────


def test_start_round_replaces_the_open_round_and_opens_the_next_against_the_new_spec(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    _bump(db, doc, 2)
    r = _decide(client, ws_repo, issue, "start_round")
    assert r.status_code == 200, r.text
    r1, r2 = _rounds(db, issue)
    assert (r1.outcome, r1.closed_at is not None) == ("superseded", True)
    assert (r2.number, r2.trigger, r2.closed_at) == (2, "spec_change", None)
    assert r2.goal == f"The spec changed: {doc.title} v1 to v2"
    assert _pinned(db, issue, doc) == 2                                      # "Built against the current spec" is green again
    view = r.json()
    gate = next(i for i in view["done"]["items"] if i["key"] == "spec_current")
    assert gate["ok"] is True
    assert _line(view) is None
    assert view["round"]["number"] == 2 and view["round"]["trigger"] == "spec_change"
    assert view["status"] == "in_progress"


def test_the_first_phase_goes_back_to_whoever_implemented_and_they_can_take_it(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    _through_review(client, ws_repo, issue, crew, owner)
    assert _next(client, ws_repo, issue)["status"] == "dev_done"             # waiting for review
    _bump(db, doc, 2)
    r = _decide(client, ws_repo, issue, "start_round")
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["status"] == "in_progress"                                   # back from dev_done, as Send back does
    ho = view["round"]["handoff"]
    assert (ho["phase"], ho["status"], ho["to"]["username"]) == ("implement", "pending", crew["coder"].username)
    assert "after the spec changed" in next(l for l in view["ledger"] if l["kind"] == "handoff_routed")["detail"]
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200


def test_starting_it_mid_build_cancels_the_agents_claim_and_hands_the_new_round_to_the_same_agent(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    db.expire_all()
    assert issue.is_locked and issue.locked_by_id == crew["coder"].id       # the coder is mid-build
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "start_round").status_code == 200
    db.expire_all()
    old = db.query(Handoff).filter(Handoff.issue_id == issue.id, Handoff.round_id == _rounds(db, issue)[0].id).all()
    assert [h.status for h in old] == ["cancelled"]                          # its claimed hand-off is gone
    assert not issue.is_locked                                               # and so is the claim-lock
    # the agent reads the new goal and takes the new round's hand-off
    client.set_user(crew["coder"])
    view = _next(client, ws_repo, issue)
    assert view["round"]["number"] == 2 and view["round"]["goal"].startswith("The spec changed:")
    assert (view["round"]["handoff"]["status"], view["round"]["handoff"]["to"]["username"]) == ("pending", crew["coder"].username)
    r = _agent(client, ws_repo, issue, "claim-handoff")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert issue.is_locked and issue.locked_by_id == crew["coder"].id
    assert _next(client, ws_repo, issue)["round"]["handoff"]["status"] == "claimed"


def test_every_changed_document_is_named_in_the_goal(client, db, ws_repo, building, make_spec_doc, owner):
    issue, doc = building
    other = make_spec_doc(readiness="agent_ready", is_locked=True)
    _link(client, ws_repo, issue, other)
    _bump(db, doc, 2)
    _bump(db, other, 2)
    line = _line(_next(client, ws_repo, issue))
    assert doc.title in line["title"] and other.title in line["title"]
    assert _decide(client, ws_repo, issue, "start_round").status_code == 200
    goal = _rounds(db, issue)[1].goal
    assert f"{doc.title} v1 to v2" in goal and f"{other.title} v1 to v2" in goal
    assert _pinned(db, issue, doc) == 2 and _pinned(db, issue, other) == 2


# ── Keep going ─────────────────────────────────────────────────────────────────────────


def test_keep_going_moves_the_pin_without_a_new_round(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    _bump(db, doc, 2)
    r = _decide(client, ws_repo, issue, "keep_going")
    assert r.status_code == 200, r.text
    rs = _rounds(db, issue)
    assert len(rs) == 1 and rs[0].closed_at is None                          # same round, still open
    assert _pinned(db, issue, doc) == 2
    assert _line(r.json()) is None
    assert r.json()["round"]["handoff"]["status"] == "claimed"               # the agent keeps working
    from app.models.issue_event import IssueEvent
    comments = [(e.payload or {}).get("comment") for e in db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id,
                                                                                       IssueEvent.event_type == "spec_change_decided")]
    assert f"Kept going on {doc.title} v2 without a new round" in comments


def test_a_spec_that_moves_again_asks_again(client, db, ws_repo, building, owner):
    issue, doc = building
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "keep_going").status_code == 200
    assert _line(_next(client, ws_repo, issue)) is None
    _bump(db, doc, 3)
    assert _line(_next(client, ws_repo, issue))["title"] == f"The spec changed ({doc.title} v2 to v3): start round 2?"


# ── who may decide, and when ───────────────────────────────────────────────────────────


def test_an_agent_can_never_choose(client, db, ws_repo, building, crew, owner):
    issue, doc = building
    _bump(db, doc, 2)
    client.set_user(crew["coder"])
    for action in ("start_round", "keep_going"):
        assert _decide(client, ws_repo, issue, action).status_code == 403
    assert len(_rounds(db, issue)) == 1 and _pinned(db, issue, doc) == 1     # nothing happened


def test_an_unknown_action_is_refused(client, db, ws_repo, building, owner):
    issue, doc = building
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "ignore").status_code == 422
    assert _pinned(db, issue, doc) == 1


def test_there_is_nothing_to_decide_without_a_moved_spec_or_an_open_round(client, db, ws_repo, building, make_issue, owner):
    issue, doc = building
    r = _decide(client, ws_repo, issue, "start_round")                       # the spec hasn't moved
    assert (r.status_code, r.json()["detail"]) == (409, "Someone already handled this spec change")
    fresh = make_issue()                                                      # no round at all
    assert _decide(client, ws_repo, fresh, "keep_going").status_code == 409
    assert len(_rounds(db, issue)) == 1


# ── two clicks ─────────────────────────────────────────────────────────────────────────


def test_two_clicks_open_one_round_and_the_second_is_told_someone_already_handled_it(client, db, ws_repo, building, owner, make_user):
    """The two requests queue on the issue lock and run one after the other; the second finds the spec already
    re-pinned and answers 409. (A real two-connection race of the lock itself is in test_concurrency.py.)"""
    issue, doc = building
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "start_round").status_code == 200
    client.set_user(make_user())                                              # a second person, same screen
    for action in ("start_round", "keep_going"):
        r = _decide(client, ws_repo, issue, action)
        assert (r.status_code, r.json()["detail"]) == (409, "Someone already handled this spec change")
    rs = _rounds(db, issue)
    assert [x.number for x in rs] == [1, 2] and rs[1].closed_at is None      # exactly one new round


def test_the_decision_runs_under_the_issue_lock(client, db, ws_repo, building, monkeypatch, owner):
    import app.api.issue_next as route
    seen = []
    real = route.lock_issue

    async def spy(db_, issue_):
        seen.append(issue_.number)
        return await real(db_, issue_)

    monkeypatch.setattr(route, "lock_issue", spy)
    issue, doc = building
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "keep_going").status_code == 200
    assert seen == [issue.number]


def test_the_plan_carries_over_when_a_spec_change_starts_a_round(client, db, ws_repo, building, crew, owner):
    """Step 4 and step 5 together: a replaced round keeps its plan on the round, and round 2 starts with the
    steps that were not finished."""
    issue, doc = building
    client.set_user(crew["coder"])
    r = client.put(f"{_iss(ws_repo, issue)}/plan", json={"steps": [{"title": "Read it", "status": "done"},
                                                                  {"title": "Build it", "status": "doing"}]})
    assert r.status_code == 200, r.text
    client.set_user(owner)
    _bump(db, doc, 2)
    assert _decide(client, ws_repo, issue, "start_round").status_code == 200
    r1 = _rounds(db, issue)[0]
    assert (r1.plan_snapshot["done"], r1.plan_snapshot["total"]) == (1, 2)
    plan = client.get(f"{_iss(ws_repo, issue)}/plan").json()
    assert [(s["title"], s["status"]) for s in plan["steps"]] == [("Build it", "pending")]
    assert plan["round"]["number"] == 2 and plan["earlier_rounds"][0]["outcome"] == "superseded"
