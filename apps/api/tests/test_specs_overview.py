"""Spec board/table overview endpoint (bead dwo)."""


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents"


def test_overview_lists_docs_with_governed_fields(client, owner, repo):
    client.post(_base(owner, repo), json={"title": "Spec A", "content_text": "a"})
    client.post(_base(owner, repo), json={"title": "Spec B", "content_text": "b"})
    r = client.get(f"{_base(owner, repo)}/specs-overview")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert {row["title"] for row in rows} >= {"Spec A", "Spec B"}
    a = next(row for row in rows if row["title"] == "Spec A")
    # governed fields present with sane defaults
    assert a["readiness"] == "draft"
    assert a["ac_total"] == 0 and a["ac_met"] == 0
    assert a["quality_aggregate"] is None
    assert a["is_locked"] is False
    assert "updated_at" in a


def test_overview_not_captured_as_doc_id(client, owner, repo):
    assert client.get(f"{_base(owner, repo)}/specs-overview").status_code == 200


def test_overview_empty_repo(client, owner, repo):
    r = client.get(f"{_base(owner, repo)}/specs-overview")
    assert r.status_code == 200 and r.json() == []
