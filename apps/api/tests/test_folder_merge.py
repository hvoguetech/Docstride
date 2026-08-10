"""Folder merge (atlas #566) — merge one folder into another: its subfolders (whole subtrees),
documents, and files move under the target, folders auto-renamed on name collision (the
uq_folder_parent_name constraint), then the source is deleted."""


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/folders"


def _mk(client, owner, repo, name, parent_id=None):
    body = {"name": name}
    if parent_id:
        body["parent_id"] = parent_id
    r = client.post(_base(owner, repo), json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _list(client, owner, repo):
    r = client.get(_base(owner, repo))
    assert r.status_code == 200, r.text
    return {f["id"]: f for f in r.json()}


def test_merge_moves_subtree_and_deletes_source(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    b = _mk(client, owner, repo, "B")
    c = _mk(client, owner, repo, "C", b)          # B/C
    d = _mk(client, owner, repo, "D", c)          # B/C/D

    r = client.post(f"{_base(owner, repo)}/{b}/merge?into={a}")
    assert r.status_code == 200, r.text

    folders = _list(client, owner, repo)
    assert folders[c]["parent_id"] == a           # C moved directly under A
    assert folders[d]["parent_id"] == c           # D's subtree preserved under C
    assert b not in folders                        # source B deleted
    assert client.get(f"{_base(owner, repo)}/{b}").status_code == 404


def test_merge_auto_renames_colliding_child(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    _mk(client, owner, repo, "X", a)              # A/X
    b = _mk(client, owner, repo, "B")
    _mk(client, owner, repo, "X", b)              # B/X (collides with A/X)

    r = client.post(f"{_base(owner, repo)}/{b}/merge?into={a}")
    assert r.status_code == 200, r.text

    folders = _list(client, owner, repo)
    kids = sorted(f["name"] for f in folders.values() if f["parent_id"] == a)
    assert kids == ["X", "X (2)"]                  # incoming X auto-renamed, both kept


def test_merge_into_self_or_descendant_rejected(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    child = _mk(client, owner, repo, "child", a)
    assert client.post(f"{_base(owner, repo)}/{a}/merge?into={a}").status_code == 400       # self
    assert client.post(f"{_base(owner, repo)}/{a}/merge?into={child}").status_code == 400   # descendant
    # both still present (no partial merge)
    folders = _list(client, owner, repo)
    assert a in folders and child in folders
