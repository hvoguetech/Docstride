"""Project identifiers and issue IDs (services/repo_identifier.py, api/issue_keys.py, api/repositories.py):
DP-9 = the project's identifier + the issue number.

The suggestion and parser tests are pure; the rest are DB-backed and skip when the dev Postgres is unreachable."""
from __future__ import annotations

import uuid

from app.services import repo_identifier as rid
from app.services.issue_ref_parser import KEY, parse_references


def test_suggest_base():
    assert rid.suggest_base("Cloud Platforms") == "CP"
    assert rid.suggest_base("demo-project") == "DP"
    assert rid.suggest_base("Analytics") == "ANA"
    assert rid.suggest_base("alpha_repo") == "AR"
    assert rid.suggest_base("myCoolApp") == "MCA"
    assert rid.suggest_base("2fa") == "FA" or rid.is_valid(rid.suggest_base("2fa"))


def test_validity():
    for ok in ("DP", "CP2", "IOS", "QA2", "ABCDEF"):
        assert rid.is_valid(ok)
    for bad in ("D", "2DP", "TOOLONG", "D-P", ""):
        assert not rid.is_valid(bad)


def test_parser_finds_keys_in_text_and_branches():
    refs = parse_references("Fix DP-9 and cp-12", "feature/dp-14-fix-thing", "UTF8 v1.0-2 x-1y")
    keys = {(r.project, r.number) for r in refs if r.kind == KEY}
    assert ("DP", 9) in keys and ("CP", 12) in keys and ("DP", 14) in keys
    assert not any(r.project == "V1" for r in refs if r.kind == KEY)


def _create(client, name, **extra):
    return client.post("/api/v1/repos", json={"name": name, **extra})


def test_create_suggests_and_issue_ids(client, db):
    name = "id-proj-" + uuid.uuid4().hex[:6]
    r = _create(client, name)
    assert r.status_code == 201, r.text
    ident = r.json()["identifier"]
    assert rid.is_valid(ident) and ident.startswith("IP")
    owner = r.json()["owner"]["username"] if r.json().get("owner") else None
    # a second project with the same initials gets a different identifier
    r2 = _create(client, "id-pear-" + uuid.uuid4().hex[:6])
    assert r2.status_code == 201 and r2.json()["identifier"] != ident


def test_create_with_identifier_and_clash(client):
    a = _create(client, "clash-a-" + uuid.uuid4().hex[:6], identifier="zq")
    assert a.status_code == 201 and a.json()["identifier"] == "ZQ"
    b = _create(client, "clash-b-" + uuid.uuid4().hex[:6], identifier="ZQ")
    assert b.status_code == 409 and "ZQ" in b.json()["detail"]
    bad = _create(client, "clash-c-" + uuid.uuid4().hex[:6], identifier="9X")
    assert bad.status_code == 422


def test_rename_keeps_alias_and_lookup(client, db, owner, repo, make_issue):
    repo.identifier = "QW"
    db.flush()
    issue = make_issue()
    base = f"/api/v1/repos/{owner.username}/{repo.name}"
    got = client.get(f"{base}/issues/{issue.number}").json()
    assert got["identifier"] == f"QW-{issue.number}"
    assert client.patch(base, json={"identifier": "QX"}).status_code == 200
    # new and old IDs both find it
    for key in (f"QX-{issue.number}", f"qw-{issue.number}"):
        r = client.get(f"/api/v1/issue-keys/{key}")
        assert r.status_code == 200, (key, r.text)
        assert r.json()["number"] == issue.number and r.json()["identifier"] == f"QX-{issue.number}"
    assert client.get("/api/v1/issue-keys/QX-999999").status_code == 404
    # the old one is reserved: another project can't take it
    other = _create(client, "alias-" + uuid.uuid4().hex[:6], identifier="QW")
    assert other.status_code == 409


def test_suggest_endpoint(client):
    r = client.get("/api/v1/repo-identifiers/suggest", params={"name": "Cloud Platforms " + uuid.uuid4().hex[:4]}).json()
    assert r["valid"] and rid.is_valid(r["suggestion"])
    r = client.get("/api/v1/repo-identifiers/suggest", params={"name": "x", "identifier": "1a"}).json()
    assert r["valid"] is False and r["available"] is False


def _rand_ident() -> str:
    return "Q" + "".join(chr(65 + int(c, 16) % 26) for c in uuid.uuid4().hex[:4])


def test_identifier_unique_across_personal_and_workspace_projects(client, db, make_user):
    """Identifiers are unique across ALL projects: a personal project can't take a workspace project's identifier
    (or anyone else's), and the refusal never names the project that holds it."""
    from app.models.repository import Repository
    from app.models.workspace import Workspace
    other = make_user()
    ws = Workspace(name="Other WS", slug="ows-" + uuid.uuid4().hex[:8], owner_id=other.id)
    db.add(ws)
    db.flush()
    held = _rand_ident()
    secret_name = "secret-" + uuid.uuid4().hex[:6]
    db.add(Repository(owner_id=other.id, name=secret_name, workspace_id=ws.id, identifier=held))
    db.flush()

    # creating a personal project with it is refused, without naming the other project
    r = _create(client, "mine-" + uuid.uuid4().hex[:6], identifier=held)
    assert r.status_code == 409 and secret_name not in r.text and "already taken" in r.json()["detail"]
    # renaming onto it is refused too
    mine = _create(client, "mine2-" + uuid.uuid4().hex[:6])
    assert mine.status_code == 201
    m = mine.json()
    r = client.patch(f"/api/v1/repos/{m['owner']['username']}/{m['name']}", json={"identifier": held})
    assert r.status_code == 409 and secret_name not in r.text
    # the live check says "in use" and gives no name
    s = client.get("/api/v1/repo-identifiers/suggest", params={"name": "x", "identifier": held}).json()
    assert s["available"] is False and s["in_use"] is True and secret_name not in str(s)
