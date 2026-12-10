"""Workspace Teams (member groups) CRUD + membership (atlas #404).

FGA dual-writes are no-ops here (RBAC_FGA_ENABLED off in tests), so these exercise the
DB source-of-truth path. The `client`/`support_ws` fixtures authenticate as the ws owner
(passes the owner/admin gate).
"""


def _teams_url(ws):
    return f"/api/v1/workspaces/{ws.slug}/teams"


def test_create_and_list_team(client, db, support_ws):
    r = client.post(_teams_url(support_ws), json={"name": "Design", "description": "design crew"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Design"
    assert body["member_count"] == 0

    r = client.get(_teams_url(support_ws))
    assert r.status_code == 200, r.text
    assert [t["name"] for t in r.json()] == ["Design"]


def test_create_requires_name(client, db, support_ws):
    r = client.post(_teams_url(support_ws), json={"name": "  "})
    assert r.status_code == 400, r.text


def test_duplicate_name_conflicts(client, db, support_ws):
    client.post(_teams_url(support_ws), json={"name": "Backend"})
    r = client.post(_teams_url(support_ws), json={"name": "Backend"})
    assert r.status_code == 409, r.text


def test_add_and_remove_member(client, db, support_ws, make_user):
    team = client.post(_teams_url(support_ws), json={"name": "QA"}).json()
    tid = team["id"]
    alice = make_user(username="qa_alice")

    r = client.post(f"{_teams_url(support_ws)}/{tid}/members", json={"username": "qa_alice"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["member_count"] == 1
    assert body["members"][0]["username"] == "qa_alice"

    # idempotent re-add
    r = client.post(f"{_teams_url(support_ws)}/{tid}/members", json={"username": "qa_alice"})
    assert r.status_code == 201 and r.json()["member_count"] == 1

    r = client.request("DELETE", f"{_teams_url(support_ws)}/{tid}/members/{alice.id}")
    assert r.status_code == 200, r.text
    assert r.json()["member_count"] == 0


def test_add_member_unknown_user_404(client, db, support_ws):
    team = client.post(_teams_url(support_ws), json={"name": "Ops"}).json()
    r = client.post(f"{_teams_url(support_ws)}/{team['id']}/members", json={"username": "ghost"})
    assert r.status_code == 404, r.text


def test_rename_and_delete_team(client, db, support_ws):
    team = client.post(_teams_url(support_ws), json={"name": "Temp"}).json()
    tid = team["id"]

    r = client.patch(f"{_teams_url(support_ws)}/{tid}", json={"name": "Renamed"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed"

    r = client.request("DELETE", f"{_teams_url(support_ws)}/{tid}")
    assert r.status_code == 204, r.text

    r = client.get(f"{_teams_url(support_ws)}/{tid}")
    assert r.status_code == 404


def test_team_scoped_to_workspace(client, db, support_ws):
    """A team id from one workspace 404s under another slug (or a bogus id)."""
    r = client.get(f"{_teams_url(support_ws)}/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404, r.text


def test_team_icon_and_colour(client, db, support_ws):
    r = client.post(_teams_url(support_ws), json={"name": "Platform", "icon": "rocket", "color": "Orange"})
    assert r.status_code == 201, r.text
    team = r.json()
    assert team["icon"] == "rocket" and team["color"] == "orange"
    tid = team["id"]
    # Change the icon only; the colour stays.
    r = client.patch(f"{_teams_url(support_ws)}/{tid}", json={"icon": "cloud"})
    assert r.json()["icon"] == "cloud" and r.json()["color"] == "orange"
    # Explicit null clears; other fields untouched.
    r = client.patch(f"{_teams_url(support_ws)}/{tid}", json={"icon": None, "color": None})
    assert r.json()["icon"] is None and r.json()["color"] is None and r.json()["name"] == "Platform"


def test_team_icon_rejects_bad_values(client, db, support_ws):
    r = client.post(_teams_url(support_ws), json={"name": "Bad", "icon": "<script>"})
    assert r.status_code == 400
    r = client.post(_teams_url(support_ws), json={"name": "Bad2", "color": "x" * 40})
    assert r.status_code == 400
