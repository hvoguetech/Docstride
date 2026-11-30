"""Renaming and deleting a project (repository) — the Projects list's ⋯ menu.

PATCH /repos/{owner}/{repo} with a new name renames it; a name the owner already uses answers 409
with a readable message (the per-owner unique constraint used to surface as a 500). Only the owner
may rename or delete. DELETE removes the project.
"""
from __future__ import annotations

from app.models.repository import Repository, RepositoryVisibility


def _url(owner, name):
    return f"/api/v1/repos/{owner.username}/{name}"


def _other_repo(db, owner, name):
    r = Repository(owner_id=owner.id, name=name, visibility=RepositoryVisibility.PRIVATE)
    db.add(r)
    db.flush()
    return r


def test_rename_and_describe(client, db, owner, repo):
    r = client.patch(_url(owner, repo.name), json={"name": "renamed-project", "description": "new words"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "renamed-project"
    db.refresh(repo)
    assert repo.name == "renamed-project" and repo.description == "new words"
    assert client.get(_url(owner, "renamed-project")).status_code == 200


def test_rename_to_a_name_already_used_is_a_clear_409(client, db, owner, repo):
    _other_repo(db, owner, "taken-name")
    r = client.patch(_url(owner, repo.name), json={"name": "taken-name"})
    assert r.status_code == 409, r.text
    assert "already have a project named 'taken-name'" in r.json()["detail"]
    db.refresh(repo)
    assert repo.name != "taken-name"


def test_rename_to_the_same_name_is_fine(client, owner, repo):
    r = client.patch(_url(owner, repo.name), json={"name": repo.name})
    assert r.status_code == 200, r.text


def test_rename_rejects_invalid_characters(client, owner, repo):
    assert client.patch(_url(owner, repo.name), json={"name": "has spaces"}).status_code == 422


def test_only_the_owner_can_rename_or_delete(client, make_user, owner, repo):
    client.set_user(make_user())
    assert client.patch(_url(owner, repo.name), json={"name": "x-name"}).status_code in (403, 404)
    assert client.delete(_url(owner, repo.name)).status_code in (403, 404)


def test_delete(client, db, owner, repo):
    rid = repo.id
    r = client.delete(_url(owner, repo.name))
    assert r.status_code == 204, r.text
    db.expire_all()
    assert db.get(Repository, rid) is None
