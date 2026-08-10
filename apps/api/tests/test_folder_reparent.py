"""Folder reparent (atlas #565) — move a folder under another / out to root, rebasing the whole
LTREE subtree, with cycle + duplicate-name guards. Also covers (a) the fix where renaming a folder
rebases its descendants' paths too, and (b) the hardening where each folder's path label carries its
id, so names that sanitize to the same string can't collide on `path`.

Assertions are on STRUCTURE (parent_id + LTREE ancestry), not exact label text, so they hold
regardless of the id-suffixed label scheme."""


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/folders"


def _mk(client, owner, repo, name, parent_id=None):
    body = {"name": name}
    if parent_id:
        body["parent_id"] = parent_id
    r = client.post(_base(owner, repo), json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _get(client, owner, repo, fid):
    r = client.get(f"{_base(owner, repo)}/{fid}")
    assert r.status_code == 200, r.text
    return r.json()


def _patch(client, owner, repo, fid, body):
    return client.patch(f"{_base(owner, repo)}/{fid}", json=body)


def _is_child_path(child: str, parent: str) -> bool:
    """child sits directly under parent in the LTREE (one label deeper)."""
    return child.startswith(parent + ".") and "." not in child[len(parent) + 1:]


def test_reparent_moves_whole_subtree(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    b = _mk(client, owner, repo, "B", a)          # under A
    c = _mk(client, owner, repo, "C", b)          # under B
    d = _mk(client, owner, repo, "D")

    r = _patch(client, owner, repo, b, {"parent_id": d})   # move B under D
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] == d
    pb, pc, pd = (_get(client, owner, repo, x)["path"] for x in (b, c, d))
    assert _is_child_path(pb, pd)                  # B now under D
    assert _is_child_path(pc, pb)                  # C's path rebased under B's new location


def test_reparent_to_root(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    b = _mk(client, owner, repo, "B", a)
    c = _mk(client, owner, repo, "C", b)

    r = _patch(client, owner, repo, b, {"parent_id": None})  # move B to root
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] is None
    pb = _get(client, owner, repo, b)["path"]
    pc = _get(client, owner, repo, c)["path"]
    assert "." not in pb                           # B is a root (single label)
    assert _is_child_path(pc, pb)                  # C follows B


def test_reparent_into_own_subtree_or_self_rejected(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    b = _mk(client, owner, repo, "B", a)
    c = _mk(client, owner, repo, "C", b)

    assert _patch(client, owner, repo, a, {"parent_id": c}).status_code == 400  # into a descendant
    assert _patch(client, owner, repo, b, {"parent_id": b}).status_code == 400  # into itself
    assert "." not in _get(client, owner, repo, a)["path"]                      # A unchanged (root)


def test_reparent_duplicate_name_rejected(client, owner, repo):
    d = _mk(client, owner, repo, "D")
    _mk(client, owner, repo, "dup", d)            # D/dup already exists
    top = _mk(client, owner, repo, "dup")         # root "dup"
    assert _patch(client, owner, repo, top, {"parent_id": d}).status_code == 409


def test_rename_rebases_descendants(client, owner, repo):
    a = _mk(client, owner, repo, "A")
    b = _mk(client, owner, repo, "B", a)
    r = _patch(client, owner, repo, a, {"name": "A2"})
    assert r.status_code == 200, r.text
    pa = _get(client, owner, repo, a)["path"]
    pb = _get(client, owner, repo, b)["path"]
    assert _is_child_path(pb, pa)                  # descendant still under A after the rename


def test_paths_unique_for_names_that_sanitize_alike(client, owner, repo):
    # "My Docs" and "My-Docs" both sanitize to "My_Docs" — the id suffix keeps their paths distinct.
    a = _mk(client, owner, repo, "My Docs")
    b = _mk(client, owner, repo, "My-Docs")
    assert _get(client, owner, repo, a)["path"] != _get(client, owner, repo, b)["path"]
