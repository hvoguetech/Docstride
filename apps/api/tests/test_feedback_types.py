"""Configurable feedback types (docs/agent-loop-plan.md, step 5 follow-up).

A workspace chooses its kinds of feedback and what each does: Sends back (a person's note of this type, given
while the round waits for review, sends the work back and opens the next round), Blocks closing (the issue can't
be closed while one is open), Only a person can drop it (an agent can't mark it won't fix) and Counts in Agents
live. Blocker, Should and Nit are built in; an owner or admin adds more under Settings → Feedback types.

DB-backed; skips when the dev Postgres is unreachable (conftest). The two-admins-at-once race is in
tests/test_concurrency.py (it needs real, separate connections)."""
from __future__ import annotations

import pytest

from app.models.feedback import FeedbackItem
from app.models.feedback_type import FeedbackType
from app.services import feedback_types as ft
from app.services import track_rollup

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


def _types(ws):
    return f"/api/v1/workspaces/{ws.slug}/feedback-types"


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _by_key(payload):
    return {t["key"]: t for t in payload["types"]}


def _add_type(client, ws, key, label, **kw):
    r = client.post(_types(ws), json={"key": key, "label": label, **kw})
    assert r.status_code == 201, r.text
    return _by_key(r.json())[key]


def _to_review(client, db, repo, issue, crew, owner):
    """Coder → builder → tester hand off, so the round now waits for a person's review. Leaves `owner` signed in."""
    client.set_user(crew["coder"])
    assert _agent(client, repo, issue, "claim-issue").status_code == 200
    assert _agent(client, repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201   # Device test produces a passing check
    assert _agent(client, repo, issue, "hand-off", note="passed").status_code == 200
    client.set_user(owner)


def _round(client, repo, issue):
    return client.get(f"{_iss(repo, issue)}/next").json()


# ── the built-in types ─────────────────────────────────────────────────────────────────────────

def test_a_workspace_starts_with_blocker_should_and_nit(client, support_ws, ws_repo):
    r = client.get(_types(support_ws))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_manage"] is True
    types = _by_key(body)
    assert list(types) == ["blocker", "should", "nit"]            # in this order
    b = types["blocker"]
    assert (b["label"], b["color"], b["is_builtin"], b["hidden"]) == ("Blocker", "red", True, False)
    assert (b["sends_back"], b["blocks_closing"], b["person_only_drop"], b["counts_in_live"]) == (True, True, True, True)
    for k in ("should", "nit"):
        t = types[k]
        assert (t["sends_back"], t["blocks_closing"], t["person_only_drop"], t["counts_in_live"]) == (False,) * 4
        assert t["can_delete"] is False                               # built-ins are never deleted


def test_reading_the_types_stores_nothing(client, db, support_ws, ws_repo):
    """A workspace nobody has changed reads the built-ins from code, so a GET writes no rows."""
    assert client.get(_types(support_ws)).status_code == 200
    assert db.query(FeedbackType).filter(FeedbackType.workspace_id == support_ws.id).count() == 0


def test_the_first_change_stores_the_built_ins(client, db, support_ws, ws_repo):
    _add_type(client, support_ws, "design", "Design")
    keys = {k for (k,) in db.query(FeedbackType.key).filter(FeedbackType.workspace_id == support_ws.id)}
    assert keys == {"blocker", "should", "nit", "design"}


# ── adding, changing and removing a type ────────────────────────────────────────────────────────

def test_add_a_custom_type(client, support_ws, ws_repo):
    t = _add_type(client, support_ws, "legal", "Legal", color="purple", blocks_closing=True)
    assert (t["label"], t["color"], t["is_builtin"], t["hidden"]) == ("Legal", "purple", False, False)
    assert (t["sends_back"], t["blocks_closing"], t["person_only_drop"], t["counts_in_live"]) == (False, True, False, False)
    assert t["position"] == 3 and t["used"] == 0 and t["can_delete"] is True
    # a second one lands after it
    assert _add_type(client, support_ws, "ux", "UX")["position"] == 4
    assert list(_by_key(client.get(_types(support_ws)).json())) == ["blocker", "should", "nit", "legal", "ux"]


def test_a_type_that_sends_back_always_blocks_closing(client, support_ws, ws_repo):
    t = _add_type(client, support_ws, "redo", "Redo", sends_back=True)
    assert t["sends_back"] is True and t["blocks_closing"] is True       # switched on for you
    # asking for the contradiction is refused
    r = client.post(_types(support_ws), json={"key": "redo2", "label": "Redo 2", "sends_back": True, "blocks_closing": False})
    assert r.status_code == 422 and "block closing" in r.json()["detail"]
    r = client.patch(f"{_types(support_ws)}/redo", json={"blocks_closing": False})
    assert r.status_code == 422
    # turning Sends back on for a type that didn't block turns Blocks closing on too
    _add_type(client, support_ws, "meh", "Meh")
    r = client.patch(f"{_types(support_ws)}/meh", json={"sends_back": True})
    assert r.status_code == 200
    m = _by_key(r.json())["meh"]
    assert m["sends_back"] is True and m["blocks_closing"] is True
    # …and Blocks closing can go back off once Sends back is off
    r = client.patch(f"{_types(support_ws)}/meh", json={"sends_back": False, "blocks_closing": False})
    assert r.status_code == 200
    m = _by_key(r.json())["meh"]
    assert m["sends_back"] is False and m["blocks_closing"] is False


@pytest.mark.parametrize("key", ["", "Design Review", "1abc", "a-b", "x" * 17, "ünï"])
def test_a_type_key_must_be_a_short_slug(client, support_ws, ws_repo, key):
    r = client.post(_types(support_ws), json={"key": key, "label": "X"})
    assert r.status_code == 422, r.text


def test_add_validates_name_colour_and_duplicates(client, support_ws, ws_repo):
    assert client.post(_types(support_ws), json={"key": "ok", "label": "   "}).status_code == 422
    assert client.post(_types(support_ws), json={"key": "ok", "label": "x" * 41}).status_code == 422
    assert client.post(_types(support_ws), json={"key": "ok", "label": "Ok", "color": "pink"}).status_code == 422
    _add_type(client, support_ws, "ok", "Ok")
    r = client.post(_types(support_ws), json={"key": "ok", "label": "Another"})
    assert r.status_code == 409
    assert client.post(_types(support_ws), json={"key": "blocker", "label": "Mine"}).status_code == 409   # a built-in's key


def test_edit_a_built_in(client, support_ws, ws_repo):
    r = client.patch(f"{_types(support_ws)}/should", json={"label": "Needs fixing", "color": "blue", "counts_in_live": True})
    assert r.status_code == 200, r.text
    t = _by_key(r.json())["should"]
    assert (t["label"], t["color"], t["counts_in_live"], t["is_builtin"]) == ("Needs fixing", "blue", True, True)
    # a rename is read straight away everywhere
    assert _by_key(client.get(_types(support_ws)).json())["should"]["label"] == "Needs fixing"
    assert client.patch(f"{_types(support_ws)}/nope", json={"label": "x"}).status_code == 404


def test_delete_only_a_custom_type_nobody_used(client, db, support_ws, ws_repo, make_issue, owner):
    _add_type(client, support_ws, "scrap", "Scrap")
    assert client.delete(f"{_types(support_ws)}/blocker").status_code == 409        # built-in
    assert client.delete(f"{_types(support_ws)}/nope").status_code == 404

    issue = make_issue()
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Scrap this", "severity": "scrap"})
    assert r.status_code == 201, r.text
    used = _by_key(client.get(_types(support_ws)).json())["scrap"]
    assert used["used"] == 1 and used["can_delete"] is False
    r = client.delete(f"{_types(support_ws)}/scrap")
    assert r.status_code == 409 and "hide it instead" in r.json()["detail"]

    _add_type(client, support_ws, "unused", "Unused")
    r = client.delete(f"{_types(support_ws)}/unused")
    assert r.status_code == 200 and "unused" not in _by_key(r.json())


def test_hide_a_type_keeps_old_notes_and_stops_new_ones(client, db, support_ws, ws_repo, make_issue):
    _add_type(client, support_ws, "ux", "UX", color="blue")
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    first = client.post(base, json={"body": "Spacing is off", "severity": "ux"}).json()["item"]
    r = client.patch(f"{_types(support_ws)}/ux", json={"hidden": True})
    assert r.status_code == 200 and _by_key(r.json())["ux"]["hidden"] is True
    # gone from what the form offers …
    listing = client.get(base).json()
    assert [t["key"] for t in listing["types"]] == ["blocker", "should", "nit"]
    # … refused for a new note … but the old note keeps its name and colour
    assert client.post(base, json={"body": "More spacing", "severity": "ux"}).status_code == 422
    kept = next(i for i in listing["items"] if i["id"] == first["id"])
    assert kept["type"]["label"] == "UX" and kept["type"]["color"] == "blue"
    # showing it again brings it back
    r = client.patch(f"{_types(support_ws)}/ux", json={"hidden": False})
    assert [t["key"] for t in client.get(base).json()["types"]] == ["blocker", "should", "nit", "ux"]


def test_at_least_one_type_stays_visible(client, support_ws, ws_repo):
    assert client.patch(f"{_types(support_ws)}/blocker", json={"hidden": True}).status_code == 200
    assert client.patch(f"{_types(support_ws)}/should", json={"hidden": True}).status_code == 200
    r = client.patch(f"{_types(support_ws)}/nit", json={"hidden": True})
    assert r.status_code == 409 and "at least one" in r.json()["detail"]


# ── who may change the types ────────────────────────────────────────────────────────────────────

def test_only_an_owner_or_admin_changes_types(client, db, make_user, support_ws, ws_repo, monkeypatch):
    from app.api import tracks as tracks_api
    member = make_user()
    monkeypatch.setattr(tracks_api, "get_user_roles", lambda username, slug: ["user"] if username == member.username else [])
    client.set_user(member)
    body = client.get(_types(support_ws)).json()
    assert body["can_manage"] is False and [t["key"] for t in body["types"]] == ["blocker", "should", "nit"]
    assert client.post(_types(support_ws), json={"key": "x", "label": "X"}).status_code == 403
    assert client.patch(f"{_types(support_ws)}/nit", json={"label": "Tiny"}).status_code == 403
    assert client.delete(f"{_types(support_ws)}/nit").status_code == 403
    # an admin can
    monkeypatch.setattr(tracks_api, "get_user_roles", lambda username, slug: ["admin"] if username == member.username else [])
    assert client.post(_types(support_ws), json={"key": "x", "label": "X"}).status_code == 201


def test_an_outsider_cannot_see_the_types(client, make_user, support_ws, ws_repo, monkeypatch):
    from app.api import tracks as tracks_api
    stranger = make_user()
    monkeypatch.setattr(tracks_api, "get_user_roles", lambda username, slug: [])
    client.set_user(stranger)
    assert client.get(_types(support_ws)).status_code == 404


def test_an_agent_can_read_but_not_change_types(client, support_ws, ws_repo, crew):
    client.set_user(crew["coder"])
    r = client.get(_types(support_ws))
    assert r.status_code == 200 and r.json()["can_manage"] is False
    assert client.post(_types(support_ws), json={"key": "x", "label": "X"}).status_code in (401, 403)
    assert client.patch(f"{_types(support_ws)}/nit", json={"label": "Tiny"}).status_code in (401, 403)


# ── the form: which types, which note sends back ────────────────────────────────────────────────

def test_the_add_feedback_form_lists_the_workspace_types(client, support_ws, ws_repo, make_issue):
    issue = make_issue()
    _add_type(client, support_ws, "legal", "Legal", color="purple", blocks_closing=True)
    listing = client.get(f"{_iss(ws_repo, issue)}/feedback-items").json()
    assert [t["key"] for t in listing["types"]] == ["blocker", "should", "nit", "legal"]
    assert listing["can_send_back"] is False                 # nothing is waiting for review


def test_a_note_with_an_unknown_type_is_refused(client, support_ws, ws_repo, make_issue):
    issue = make_issue()
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "x", "severity": "urgent"})
    assert r.status_code == 422 and "blocker, should, nit" in r.json()["detail"]


def test_a_project_without_a_workspace_uses_the_three_built_ins(client, db, repo, make_issue):
    assert repo.workspace_id is None
    issue = make_issue()
    base = f"{_iss(repo, issue)}/feedback-items"
    listing = client.get(base).json()
    assert [t["key"] for t in listing["types"]] == ["blocker", "should", "nit"]
    r = client.post(base, json={"body": "Broken", "severity": "blocker"})
    assert r.status_code == 201 and r.json()["item"]["type"]["sends_back"] is True


# ── what a type does ────────────────────────────────────────────────────────────────────────────

def test_a_blocker_note_while_waiting_for_review_sends_the_work_back(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    assert client.get(base).json()["can_send_back"] is True
    r = client.post(base, json={"body": "Login crashes on Android 14", "severity": "blocker"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["sent_back"] == 2                              # round 2 opened
    it = db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id).one()      # one note, not two
    assert it.severity == "blocker" and it.status == "open" and it.round.number == 1
    nxt = _round(client, ws_repo, issue)
    assert nxt["round"]["number"] == 2
    gate = next(i for i in nxt["done"]["items"] if i["key"] == "feedback_blockers")
    assert gate["ok"] is False and nxt["done"]["can_close"] is False


def test_a_note_that_doesnt_send_back_joins_the_round_without_sending_anything(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Typo in the toast", "severity": "nit"})
    assert r.status_code == 201 and r.json()["sent_back"] is None
    assert _round(client, ws_repo, issue)["round"]["number"] == 1


def test_a_custom_type_can_send_back_too(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    _add_type(client, support_ws, "redo", "Redo", color="red", sends_back=True)
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Start the form again", "severity": "redo"})
    assert r.status_code == 201, r.text
    assert r.json()["sent_back"] == 2
    assert r.json()["item"]["type"]["label"] == "Redo"


def test_turning_sends_back_off_for_blocker_stops_it(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    """The behaviours are the workspace's to choose — Blocker is only the default."""
    assert client.patch(f"{_types(support_ws)}/blocker", json={"sends_back": False}).status_code == 200
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Crash", "severity": "blocker"})
    assert r.status_code == 201 and r.json()["sent_back"] is None
    assert _round(client, ws_repo, issue)["round"]["number"] == 1
    # it still blocks closing
    gate = next(i for i in _round(client, ws_repo, issue)["done"]["items"] if i["key"] == "feedback_blockers")
    assert gate["ok"] is False


def test_a_sending_back_note_while_the_round_is_being_worked_just_joins_it(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200          # round 1, in progress
    client.set_user(owner)
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    assert client.get(base).json()["can_send_back"] is False
    r = client.post(base, json={"body": "Also handle the offline case", "severity": "blocker"})
    assert r.status_code == 201 and r.json()["sent_back"] is None
    assert _round(client, ws_repo, issue)["round"]["number"] == 1                    # still round 1 — it joined it
    assert client.get(base).json()["summary"]["blockers_open"] == 1


def test_an_agents_note_never_sends_back(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    client.set_user(crew["tester"])
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Flaky on a slow network", "severity": "blocker"})
    assert r.status_code == 201 and r.json()["sent_back"] is None
    client.set_user(owner)
    assert _round(client, ws_repo, issue)["round"]["number"] == 1


def test_two_people_adding_a_sending_back_note_open_one_round(client, db, ws_repo, mobile, crew, make_issue, owner, make_user):
    """The second note arrives after the first has already sent the work back, so it joins round 2."""
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    assert client.post(base, json={"body": "Crash on launch", "severity": "blocker"}).json()["sent_back"] == 2
    other = make_user()
    client.set_user(other)
    r = client.post(base, json={"body": "Also a crash on rotate", "severity": "blocker"})
    assert r.status_code == 201 and r.json()["sent_back"] is None
    assert _round(client, ws_repo, issue)["round"]["number"] == 2
    assert client.get(base).json()["summary"]["blockers_open"] == 2


def test_the_send_back_button_still_files_a_blocker_even_if_blocker_is_hidden(client, db, support_ws, ws_repo, mobile, crew,
                                                                               make_issue, owner):
    assert client.patch(f"{_types(support_ws)}/nit", json={"hidden": True}).status_code == 200
    assert client.patch(f"{_types(support_ws)}/blocker", json={"hidden": True}).status_code == 200
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    r = client.post(f"{_iss(ws_repo, issue)}/next/send-back", json={"reason": "Wrong colour on the CTA"})
    assert r.status_code == 200, r.text
    it = db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id).one()
    assert it.severity == "blocker" and it.status == "open"


def test_only_a_person_can_drop_a_type_marked_so(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    _add_type(client, support_ws, "legal", "Legal", blocks_closing=True, person_only_drop=True)
    _add_type(client, support_ws, "style", "Style")
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    legal = client.post(base, json={"body": "Add the disclaimer", "severity": "legal"}).json()["item"]
    style = client.post(base, json={"body": "Align the icons", "severity": "style"}).json()["item"]
    client.set_user(crew["coder"])
    r = client.post(f"{base}/{legal['id']}/address", json={"status": "wont_fix", "note": "not needed"})
    assert r.status_code == 403 and "legal" in r.json()["detail"].lower()
    # an ordinary type an agent may drop, with a reason
    assert client.post(f"{base}/{style['id']}/address", json={"status": "wont_fix", "note": "out of scope"}).status_code == 200
    # a person can drop the protected one
    client.set_user(owner)
    r = client.post(f"{base}/{legal['id']}/address", json={"status": "wont_fix", "note": "legal signed off"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "wont_fix"


def test_only_types_that_block_closing_hold_the_done_gate(client, support_ws, ws_repo, mobile, make_issue):
    _add_type(client, support_ws, "legal", "Legal", blocks_closing=True)
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    client.post(base, json={"body": "Colour tweak", "severity": "should"})
    items = _round(client, ws_repo, issue)["done"]["items"]
    assert not any(i["key"] == "feedback_blockers" for i in items)                   # a Should doesn't gate
    legal = client.post(base, json={"body": "Add the notice", "severity": "legal"}).json()
    assert legal["summary"]["blockers_open"] == 1
    gate = next(i for i in _round(client, ws_repo, issue)["done"]["items"] if i["key"] == "feedback_blockers")
    assert gate["ok"] is False and "Add the notice" in gate["detail"]
    client.post(f"{base}/{legal['item']['id']}/address", json={"note": "added"})
    gate = next(i for i in _round(client, ws_repo, issue)["done"]["items"] if i["key"] == "feedback_blockers")
    assert gate["ok"] is True


def test_changing_a_types_behaviour_applies_to_notes_already_given(client, support_ws, ws_repo, mobile, make_issue):
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    client.post(base, json={"body": "Colour tweak", "severity": "should"})
    assert client.get(base).json()["summary"]["blockers_open"] == 0
    assert client.patch(f"{_types(support_ws)}/should", json={"blocks_closing": True}).status_code == 200
    assert client.get(base).json()["summary"]["blockers_open"] == 1                  # the note didn't change, its type did
    assert client.patch(f"{_types(support_ws)}/should", json={"blocks_closing": False}).status_code == 200
    assert client.get(base).json()["summary"]["blockers_open"] == 0


def test_a_person_changes_a_notes_type_to_another_and_it_never_sends_back(client, db, support_ws, ws_repo, mobile, crew,
                                                                           make_issue, owner):
    issue = make_issue()
    _to_review(client, db, ws_repo, issue, crew, owner)
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    it = client.post(base, json={"body": "Spacing", "severity": "should"}).json()["item"]
    r = client.patch(f"{base}/{it['id']}", json={"severity": "blocker"})
    assert r.status_code == 200 and r.json()["item"]["severity"] == "blocker"
    assert _round(client, ws_repo, issue)["round"]["number"] == 1                    # re-typing a note never sends back
    assert client.patch(f"{base}/{it['id']}", json={"severity": "nope"}).status_code == 422


def test_a_hidden_type_stays_usable_on_the_note_that_has_it(client, support_ws, ws_repo, make_issue):
    _add_type(client, support_ws, "ux", "UX")
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    it = client.post(base, json={"body": "Spacing", "severity": "ux"}).json()["item"]
    client.patch(f"{_types(support_ws)}/ux", json={"hidden": True})
    assert client.patch(f"{base}/{it['id']}", json={"severity": "ux"}).status_code == 200      # keeps it
    other = client.post(base, json={"body": "Another", "severity": "nit"}).json()["item"]
    assert client.patch(f"{base}/{other['id']}", json={"severity": "ux"}).status_code == 422   # can't pick it


# ── Agents live and the digest ──────────────────────────────────────────────────────────────────

def test_counts_in_agents_live_follows_the_type(client, db, support_ws, ws_repo, mobile, make_issue):
    _add_type(client, support_ws, "legal", "Legal", counts_in_live=True)
    issue = make_issue()
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    client.post(base, json={"body": "Nit", "severity": "nit"})
    client.post(base, json={"body": "Should", "severity": "should"})

    def open_blockers():
        rows = track_rollup.rollup(db, [ws_repo.id])
        return sum(r["open_blockers"] for r in rows)

    assert open_blockers() == 0
    client.post(base, json={"body": "Notice missing", "severity": "legal"})
    assert open_blockers() == 1
    client.post(base, json={"body": "Crash", "severity": "blocker"})
    assert open_blockers() == 2
    # switch it off for Legal and it drops out, the note itself unchanged
    assert client.patch(f"{_types(support_ws)}/legal", json={"counts_in_live": False}).status_code == 200
    assert open_blockers() == 1


# ── service-level rules ─────────────────────────────────────────────────────────────────────────

def test_keys_with_reads_a_behaviour_from_the_types(db, support_ws):
    assert ft.keys_with(db, support_ws.id, "sends_back") == {"blocker"}
    assert ft.keys_with(db, support_ws.id, "blocks_closing") == {"blocker"}
    assert ft.keys_with(db, None, "counts_in_live") == {"blocker"}
    ft.create(db, support_ws.id, key="legal", label="Legal", blocks_closing=True)
    assert ft.keys_with(db, support_ws.id, "blocks_closing") == {"blocker", "legal"}
    with pytest.raises(AssertionError):
        ft.keys_with(db, support_ws.id, "bogus")


def test_a_key_no_type_has_reads_as_a_plain_grey_note(db, support_ws):
    t = ft.type_for(db, support_ws.id, "gone")
    assert t.label == "gone" and t.color == "grey"
    assert not (t.sends_back or t.blocks_closing or t.person_only_drop or t.counts_in_live)


def test_types_of_different_workspaces_are_separate(client, db, make_user, support_ws, ws_repo):
    from app.models.workspace import Workspace
    other = Workspace(name="Other", slug="other-" + support_ws.slug[-8:], owner_id=support_ws.owner_id)
    db.add(other)
    db.flush()
    _add_type(client, support_ws, "legal", "Legal")
    assert "legal" in _by_key(client.get(_types(support_ws)).json())
    assert "legal" not in _by_key(client.get(_types(other)).json())


def test_get_feedback_tells_an_agent_which_types_it_can_give(client, support_ws, ws_repo, mobile, crew, make_issue, owner):
    _add_type(client, support_ws, "legal", "Legal", blocks_closing=True, person_only_drop=True)
    client.patch(f"{_types(support_ws)}/nit", json={"hidden": True})
    issue = make_issue()
    client.post(f"{_iss(ws_repo, issue)}/feedback-items", json={"body": "Add the notice", "severity": "legal"})
    client.set_user(crew["coder"])
    fb = client.get(f"{_iss(ws_repo, issue)}/feedback").json()
    types = {t["key"]: t for t in fb["feedback_types"]}
    assert list(types) == ["blocker", "should", "legal"]                         # the visible ones, in order
    assert types["legal"] == {"key": "legal", "label": "Legal", "blocks_closing": True, "person_only_drop": True,
                              "sends_back": False}
    assert types["blocker"]["sends_back"] is True
    assert [i["type"]["label"] for i in fb["feedback_items"]] == ["Legal"]       # each note says what it does
    assert fb["feedback_summary"]["blockers_open"] == 1
