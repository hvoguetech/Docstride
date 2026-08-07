"""Locate — cross-artifact search (atlas #394)."""

from app.models.document import DocumentChunk


def _url(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/locate"


def test_locate_min_length(client, owner, repo):
    r = client.get(_url(owner, repo), params={"q": "a"})
    assert r.status_code == 422   # q min_length=2


def test_locate_finds_and_stitches(client, db, owner, repo, make_spec_doc, make_issue, link_issue_doc):
    spec = make_spec_doc()
    db.add(DocumentChunk(document_id=spec.id, revision_id=spec.current_revision_id, chunk_index=0,
                         heading="Rate limiting", content="Requests are rate limited per token.", token_count=8))
    iss = make_issue()
    iss.title = "Rate limiting middleware"
    db.flush()
    link_issue_doc(iss, spec)   # issue ↔ spec link (issue_document_table)

    r = client.get(_url(owner, repo), params={"q": "rate"})
    assert r.status_code == 200, r.text
    body = r.json()

    # DEFINED — the spec chunk surfaced.
    assert any(s["id"] == str(spec.id) for s in body["specs"])
    # TRACKED — the issue surfaced AND is stitched to the spec it's linked to.
    matched = [i for i in body["issues"] if i["number"] == iss.number]
    assert matched, body["issues"]
    assert any(sp["id"] == str(spec.id) for sp in matched[0]["specs"])
    # IMPLEMENTED lane is present (empty here — no code indexed in the test).
    assert "code" in body


def test_reverse_lookup_pr_to_spec_section_acs(client, db, owner, repo, make_spec_doc, make_issue, make_section, make_ac):
    from app.models.linked_pr import LinkedPullRequest
    spec = make_spec_doc()
    iss = make_issue()
    sec = make_section(spec, title="Rate limiting")
    sec.linked_issue_id = iss.id                       # this section implements the issue
    ac = make_ac(sec)
    db.add(LinkedPullRequest(issue_id=iss.id, repository_id=repo.id, github_pr_number=88,
                             github_pr_url="https://x/pr/88", title="rl", state="merged"))
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/reverse-lookup", params={"ref": "#88"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "pr"
    matched = [i for i in body["issues"] if i["number"] == iss.number]
    assert matched, body
    secs = matched[0]["specs"][0]["sections"] if matched[0]["specs"] else []
    assert any(s["title"] == "Rate limiting" for s in secs)                       # → spec section
    assert any(a["description"] == ac.description for s in secs for a in s["acs"])  # → its ACs


def test_reverse_lookup_file_returns_note(client, owner, repo):
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/reverse-lookup",
                   params={"ref": "app/api/rate_limit.py"})
    assert r.status_code == 200
    assert r.json()["kind"] == "file" and r.json()["note"]
