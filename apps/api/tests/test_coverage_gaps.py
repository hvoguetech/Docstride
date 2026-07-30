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
