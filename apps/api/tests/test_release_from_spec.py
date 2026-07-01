"""Create-release-from-spec: the spec becomes ONE tracked issue (title/body seeded from
the doc) attached to the new release, and the spec document is linked as the release's
reference (doc → release pointer).
"""

import uuid

from app.models.issue import Issue
from app.models.release import Release
from app.models.reference import issue_document_table, release_document_table
from app.services import release_seed


def _url(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/releases"


def _release_issues(client, owner, repo, release_id):
    return client.get(f"{_url(owner, repo)}/{release_id}/issues").json()


def test_create_from_spec_creates_one_issue(client, db, repo, owner, make_spec_doc):
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo), json={"spec_document_id": str(doc.id)})
    assert resp.status_code == 201, resp.text
    rel_id = resp.json()["id"]

    # Exactly one issue, seeded from the doc, attached to the release.
    issues = db.query(Issue).filter(Issue.release_id == uuid.UUID(rel_id)).all()
    assert len(issues) == 1
    assert issues[0].title == doc.title
    assert issues[0].body  # seeded body, not empty

    # The issue is linked to the source doc, and the doc is the release's reference.
    issue_link = db.execute(
        issue_document_table.select().where(
            issue_document_table.c.issue_id == issues[0].id,
            issue_document_table.c.document_id == doc.id)
    ).first()
    assert issue_link is not None
    rel_link = db.execute(
        release_document_table.select().where(
            release_document_table.c.release_id == uuid.UUID(rel_id),
            release_document_table.c.document_id == doc.id)
    ).first()
    assert rel_link is not None


def test_seeded_issue_visible_via_release_issues_api(client, repo, owner, make_spec_doc):
    doc = make_spec_doc()
    rel_id = client.post(_url(owner, repo), json={"spec_document_id": str(doc.id)}).json()["id"]
    issues = _release_issues(client, owner, repo, rel_id)
    nums = issues.get("issues", issues) if isinstance(issues, dict) else issues
    assert len(nums) == 1


def test_create_from_spec_seeds_name_from_doc_title(client, repo, owner, make_spec_doc):
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo), json={"spec_document_id": str(doc.id)})
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == doc.title


def test_explicit_name_overrides_spec_title(client, repo, owner, make_spec_doc):
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo), json={"name": "v2.0", "spec_document_id": str(doc.id)})
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "v2.0"


def test_create_from_multiple_specs_one_issue(client, db, repo, owner, make_spec_doc):
    """New release from specs: several docs → create release + ONE issue for the selection."""
    d1, d2, d3 = make_spec_doc(), make_spec_doc(), make_spec_doc()
    resp = client.post(_url(owner, repo), json={
        "name": "Q3 bundle",
        "spec_document_ids": [str(d1.id), str(d2.id), str(d3.id)],
    })
    assert resp.status_code == 201, resp.text
    rel_id = resp.json()["id"]
    # One issue for the whole selection, linked to all three docs.
    issues = db.query(Issue).filter(Issue.release_id == uuid.UUID(rel_id)).all()
    assert len(issues) == 1
    links = db.execute(
        issue_document_table.select().where(
            issue_document_table.c.issue_id == issues[0].id)
    ).fetchall()
    assert {r.document_id for r in links} == {d1.id, d2.id, d3.id}


def test_create_from_multiple_specs_seeds_name_from_first(client, repo, owner, make_spec_doc):
    d1, d2 = make_spec_doc(), make_spec_doc()
    resp = client.post(_url(owner, repo), json={"spec_document_ids": [str(d1.id), str(d2.id)]})
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == d1.title


def test_create_from_multiple_specs_unknown_404(client, repo, owner, make_spec_doc):
    d1 = make_spec_doc()
    resp = client.post(_url(owner, repo), json={
        "spec_document_ids": [str(d1.id), str(uuid.uuid4())]})
    assert resp.status_code == 404


def test_create_requires_name_or_spec(client, repo, owner):
    resp = client.post(_url(owner, repo), json={"description": "no name, no spec"})
    assert resp.status_code == 422


def test_create_from_unknown_spec_404(client, repo, owner):
    resp = client.post(_url(owner, repo), json={"spec_document_id": str(uuid.uuid4())})
    assert resp.status_code == 404


def test_plain_create_still_works(client, repo, owner):
    resp = client.post(_url(owner, repo), json={"name": "v1.0", "description": "manual"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "v1.0"


def _create_release(client, owner, repo, name):
    return client.post(_url(owner, repo), json={"name": name}).json()["id"]


def test_attach_multiple_docs_creates_one_issue(client, db, repo, owner, make_spec_doc):
    """Multi-select N docs → all linked + ONE issue for the whole selection."""
    rel_id = _create_release(client, owner, repo, "bundle-rel")
    d1, d2 = make_spec_doc(), make_spec_doc()
    resp = client.post(
        f"{_url(owner, repo)}/{rel_id}/attach-documents",
        json={"document_ids": [str(d1.id), str(d2.id)]},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["issue_number"] is not None

    # Exactly one issue for the two docs, attached to the release.
    issues = db.query(Issue).filter(Issue.release_id == uuid.UUID(rel_id)).all()
    assert len(issues) == 1
    # …linked to BOTH docs.
    links = db.execute(
        issue_document_table.select().where(
            issue_document_table.c.issue_id == issues[0].id)
    ).fetchall()
    assert {r.document_id for r in links} == {d1.id, d2.id}
    # …and both docs are release references.
    rel_links = db.execute(
        release_document_table.select().where(
            release_document_table.c.release_id == uuid.UUID(rel_id))
    ).fetchall()
    assert {r.document_id for r in rel_links} == {d1.id, d2.id}


def test_attach_docs_link_only_creates_no_issue(client, db, repo, owner, make_spec_doc):
    rel_id = _create_release(client, owner, repo, "refs-only")
    d1 = make_spec_doc()
    resp = client.post(
        f"{_url(owner, repo)}/{rel_id}/attach-documents",
        json={"document_ids": [str(d1.id)], "create_issue": False},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["issue_number"] is None
    assert db.query(Issue).filter(Issue.release_id == uuid.UUID(rel_id)).count() == 0


def test_attach_custom_issue_title(client, db, repo, owner, make_spec_doc):
    rel_id = _create_release(client, owner, repo, "titled")
    d1, d2 = make_spec_doc(), make_spec_doc()
    client.post(
        f"{_url(owner, repo)}/{rel_id}/attach-documents",
        json={"document_ids": [str(d1.id), str(d2.id)], "issue_title": "Ship the bundle"},
    )
    issue = db.query(Issue).filter(Issue.release_id == uuid.UUID(rel_id)).first()
    assert issue.title == "Ship the bundle"


def test_attach_unknown_doc_404(client, repo, owner, make_spec_doc):
    rel_id = _create_release(client, owner, repo, "bad-doc")
    d1 = make_spec_doc()
    resp = client.post(
        f"{_url(owner, repo)}/{rel_id}/attach-documents",
        json={"document_ids": [str(d1.id), str(uuid.uuid4())]},
    )
    assert resp.status_code == 404


# ── rollup (audit manifest) + release notes ──────────────────────────────────

def test_rollup_aggregates_issues_prs_commits(client, db, repo, owner, make_issue):
    from app.models.release import Release
    from app.models.linked_pr import LinkedPullRequest
    from app.models.linked_commit import LinkedCommit
    rel = Release(name="rollup-rel", repository_id=repo.id)
    db.add(rel); db.flush()
    i1, i2 = make_issue(), make_issue()
    i1.release_id = rel.id; i1.type = "feature"; i1.title = "Add search"
    i2.release_id = rel.id; i2.type = "bug"; i2.title = "Fix crash"
    db.add(LinkedPullRequest(issue_id=i1.id, repository_id=repo.id, github_pr_number=5,
                             github_pr_url="https://gh/x/pull/5", title="search PR", state="merged"))
    db.add(LinkedCommit(issue_id=i2.id, repository_id=repo.id, commit_sha="abc1234",
                        message="fix", author="dev"))
    db.flush()

    resp = client.get(f"{_url(owner, repo)}/{rel.id}/rollup")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"] == {"issues": 2, "pull_requests": 1, "commits": 1,
                               "open_issues": body["summary"]["open_issues"]}
    assert len(body["issues"]) == 2
    assert body["pull_requests"][0]["number"] == 5
    assert body["commits"][0]["short_sha"] == "abc1234"


def test_release_notes_grouped_by_type(client, db, repo, owner, make_issue):
    from app.models.release import Release
    from app.models.linked_pr import LinkedPullRequest
    rel = Release(name="v1.2", repository_id=repo.id)
    db.add(rel); db.flush()
    feat, fix = make_issue(), make_issue()
    feat.release_id = rel.id; feat.type = "feature"; feat.title = "Dark mode"
    fix.release_id = rel.id; fix.type = "bug"; fix.title = "Crash on save"
    db.add(LinkedPullRequest(issue_id=feat.id, repository_id=repo.id, github_pr_number=9,
                             github_pr_url="https://gh/x/pull/9", title="dark", state="merged"))
    db.flush()

    md = client.get(f"{_url(owner, repo)}/{rel.id}/release-notes").json()["markdown"]
    assert "# v1.2" in md
    assert "### Features" in md and "### Fixes" in md
    assert "Dark mode" in md and "#9" in md          # feature entry + its PR ref
    assert md.index("### Features") < md.index("### Fixes")   # section order


def test_release_notes_empty_release(client, db, repo, owner):
    from app.models.release import Release
    rel = Release(name="empty", repository_id=repo.id)
    db.add(rel); db.flush()
    md = client.get(f"{_url(owner, repo)}/{rel.id}/release-notes").json()["markdown"]
    assert "# empty" in md and "No issues" in md


def test_release_notes_polish_uses_llm(client, db, repo, owner, make_issue, monkeypatch):
    """polish=true returns the deterministic markdown AND the LLM-polished prose."""
    from app.models.release import Release
    from app.services import llm_router
    monkeypatch.setattr(llm_router, "complete", lambda **k: "Polished prose ✨")
    rel = Release(name="v2", repository_id=repo.id)
    db.add(rel); db.flush()
    i = make_issue(); i.release_id = rel.id; i.type = "feature"
    db.flush()
    body = client.get(f"{_url(owner, repo)}/{rel.id}/release-notes?polish=true").json()
    assert body["markdown"].startswith("# v2")   # deterministic source of truth preserved
    assert body["polished"] == "Polished prose ✨"


def test_release_notes_polish_degrades_without_llm(client, db, repo, owner, make_issue, monkeypatch):
    """When the LLM is unavailable, polish=true degrades to deterministic (polished null)."""
    from app.models.release import Release
    from app.services import llm_router
    monkeypatch.setattr(llm_router, "complete", lambda **k: None)
    rel = Release(name="v3", repository_id=repo.id)
    db.add(rel); db.flush()
    body = client.get(f"{_url(owner, repo)}/{rel.id}/release-notes?polish=true").json()
    assert body["markdown"].startswith("# v3")
    assert body["polished"] is None


def test_rollup_404_unknown_release(client, repo, owner):
    assert client.get(f"{_url(owner, repo)}/{uuid.uuid4()}/rollup").status_code == 404


def test_seed_is_idempotent(db, repo, owner, make_spec_doc):
    """Re-seeding the same spec into the same release makes no second issue / dup link."""
    doc = make_spec_doc()
    rel = Release(name="rel-x", repository_id=repo.id)
    db.add(rel); db.flush()

    first = release_seed.seed_release_from_spec(db, rel, doc, author_id=owner.id)
    second = release_seed.seed_release_from_spec(db, rel, doc, author_id=owner.id)
    assert first is not None
    assert second is None                      # already seeded → no new issue
    issues = db.query(Issue).filter(Issue.release_id == rel.id).all()
    assert len(issues) == 1                     # exactly one issue
    links = db.execute(
        release_document_table.select().where(
            release_document_table.c.release_id == rel.id)
    ).fetchall()
    assert len(links) == 1                      # doc linked once
