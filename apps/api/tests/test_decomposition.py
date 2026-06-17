"""Spec -> work decomposition tests (bead wq5).

generate-issues now (1) carries the section's acceptance criteria into the issue
body, and (2) returns the response shape the frontend reads (``issues_created`` and
per-issue ``section_id``) — previously it returned ``created``/``section`` and the UI
banner rendered "Created undefined issue(s)".
"""

from app.models.issue import Issue
from app.models.document import ACCategory


def _generate_url(repo, doc):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}/generate-issues"


def test_generate_issues_propagates_acceptance_criteria(
    client, db, repo, make_spec_doc, make_section, make_ac
):
    doc = make_spec_doc()
    section = make_section(doc, title="Login flow")
    ac_func = make_ac(section, category=ACCategory.functional)
    ac_sec = make_ac(section, category=ACCategory.security)

    resp = client.post(_generate_url(repo, doc))
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # Frontend contract: count under 'issues_created', link under 'section_id'.
    assert data["issues_created"] == 1
    assert data["issues"][0]["section_id"] == str(section.id)

    issue = db.query(Issue).filter(
        Issue.repository_id == repo.id, Issue.title == "Login flow"
    ).one()
    # The ACs the close gate will later enforce are present in the issue body.
    assert ac_func.description in issue.body
    assert ac_sec.description in issue.body
    assert "[functional]" in issue.body
    assert "[security]" in issue.body
    assert doc.title in issue.body


def test_generate_issues_no_sections_reports_zero(client, repo, make_spec_doc):
    doc = make_spec_doc()
    resp = client.post(_generate_url(repo, doc))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["issues_created"] == 0
    assert body["issues"] == []
