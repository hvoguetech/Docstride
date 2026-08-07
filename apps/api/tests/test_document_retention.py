"""Records management (DMS governance): legal hold + retention block document deletion."""


def _base(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_legal_hold_blocks_delete_until_released(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    r = client.post(f"{base}/legal-hold", json={"on": True, "reason": "litigation"})
    assert r.status_code == 200 and r.json()["legal_hold"] is True
    assert client.delete(base).status_code == 409           # held → blocked
    client.post(f"{base}/legal-hold", json={"on": False})
    assert client.delete(base).status_code == 204           # released → deletable


def test_future_retention_blocks_delete(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    r = client.post(f"{base}/retention", json={"retention_until": "2099-01-01T00:00:00Z"})
    assert r.status_code == 200 and r.json()["retention_until"].startswith("2099")
    assert client.delete(base).status_code == 409           # within retention → blocked
    client.post(f"{base}/retention", json={"retention_until": None})
    assert client.delete(base).status_code == 204           # retention cleared → deletable


def test_past_retention_allows_delete(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    client.post(f"{base}/retention", json={"retention_until": "2000-01-01T00:00:00Z"})
    assert client.delete(base).status_code == 204           # retention passed → deletable
