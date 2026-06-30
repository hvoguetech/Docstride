"""GET single-revision content (for the diff/restore UI) — bead 3dv."""


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents"


def test_get_revision_returns_full_content(client, owner, repo):
    doc = client.post(_base(owner, repo), json={"title": "Spec", "content_text": "version one body"}).json()
    revs = client.get(f"{_base(owner, repo)}/{doc['id']}/revisions").json()
    assert len(revs) == 1
    rid = revs[0]["id"]
    r = client.get(f"{_base(owner, repo)}/{doc['id']}/revisions/{rid}")
    assert r.status_code == 200, r.text
    assert r.json()["content_text"] == "version one body"   # summaries omit this; this endpoint includes it


def test_get_revision_404_for_unknown(client, owner, repo):
    doc = client.post(_base(owner, repo), json={"title": "Spec2", "content_text": "x"}).json()
    r = client.get(f"{_base(owner, repo)}/{doc['id']}/revisions/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
