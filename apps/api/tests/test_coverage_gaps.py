"""GET /documents/{id}/coverage-gaps — REQUIREMENT sections with no implementing issue (atlas #361).
Prose sections (Goals/Overview/…) are excluded; covered sections (with a linked issue) aren't gaps."""


def test_coverage_gaps_excludes_prose_and_covered(client, owner, repo, make_spec_doc, make_issue, db):
    from app.models.document import SpecSection
    doc = make_spec_doc()
    goals = SpecSection(document_id=doc.id, title="Goals", content="", position=0, level=2)             # prose → excluded
    fr = SpecSection(document_id=doc.id, title="Functional Requirements", content="", position=1, level=2)  # requirement, no issue → gap
    api = SpecSection(document_id=doc.id, title="API", content="", position=2, level=2)                 # requirement, has issue → covered
    db.add_all([goals, fr, api]); db.flush()
    issue = make_issue()
    api.linked_issue_id = issue.id
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/coverage-gaps").json()
    assert r["requirement_sections_total"] == 2        # FR + API (Goals excluded as prose)
    assert r["covered_count"] == 1                       # API
    assert r["uncovered_count"] == 1                     # FR
    assert [g["title"] for g in r["gaps"]] == ["Functional Requirements"]


def test_coverage_gaps_all_covered(client, owner, repo, make_spec_doc, make_issue, db):
    from app.models.document import SpecSection
    doc = make_spec_doc()
    fr = SpecSection(document_id=doc.id, title="Functional Requirements", content="", position=0, level=2)
    db.add(fr); db.flush()
    issue = make_issue()
    fr.linked_issue_id = issue.id
    db.flush()
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/coverage-gaps").json()
    assert r["uncovered_count"] == 0 and r["gaps"] == [] and r["covered_count"] == 1


def _release(db, repo, owner):
    from app.models.release import Release, ReleaseState
    rel = Release(repository_id=repo.id, name="v1", state=ReleaseState.PLANNED, owner_id=owner.id)
    db.add(rel); db.flush()
    return rel


def test_coverage_distinguishes_scheduled_vs_unscheduled(client, owner, repo, make_spec_doc, make_issue, db):
    """A requirement with an issue is only 'scheduled' if that issue is in a release; an issue in
    the backlog (no release) leaves its requirement covered-but-unscheduled (atlas #361)."""
    from app.models.document import SpecSection
    doc = make_spec_doc()
    a = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    b = SpecSection(document_id=doc.id, title="Billing", content="", position=1, level=2)
    db.add_all([a, b]); db.flush()
    rel = _release(db, repo, owner)
    scheduled = make_issue(); scheduled.release_id = rel.id
    backlog = make_issue()                                   # no release
    a.linked_issue_id = scheduled.id
    b.linked_issue_id = backlog.id
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/coverage-gaps").json()
    assert r["uncovered_count"] == 0                          # both have issues → no gap
    assert r["scheduled_count"] == 1                          # Auth is in a release
    assert r["unscheduled_count"] == 1                        # Billing is in the backlog
    assert [s["title"] for s in r["unscheduled"]] == ["Billing"]


def test_detaching_issue_from_release_makes_requirement_unscheduled(client, owner, repo, make_spec_doc, make_issue, db):
    """The scenario: moving a spec's issue out of a release must surface its requirement as
    unscheduled (it stays covered — the section link is untouched — but no longer scheduled)."""
    from app.models.document import SpecSection
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    rel = _release(db, repo, owner)
    issue = make_issue(); issue.release_id = rel.id
    sec.linked_issue_id = issue.id
    db.flush()
    url = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/coverage-gaps"
    assert client.get(url).json()["unscheduled_count"] == 0  # in a release → scheduled

    issue.release_id = None                                   # detach to backlog
    db.flush()
    r = client.get(url).json()
    assert r["uncovered_count"] == 0                          # still covered (link intact)
    assert r["unscheduled_count"] == 1 and [s["title"] for s in r["unscheduled"]] == ["Auth"]
