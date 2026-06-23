"""P5 (Postgres consolidation, minus the lock subsystem): the non-lock Dolt callers are
now Postgres-only.

  - POST /beads/sync-sections creates one Issue per spec section (external_ref = section id),
    sequentially blocked, and links each section to its issue,
  - POST /beads/create creates a Postgres Issue (+ optional 'parent' edge),
  - GET /beads/{id} returns the Postgres Issue (resolved by external_ref or UUID).

The Dolt engine + the section-lock subsystem (spec_transactions) remain by design.
Real-Postgres savepoint harness (conftest.py).
"""

import uuid

from app.models.issue import Issue, IssueState
from app.models.issue_dependency import IssueDependency
from app.models.reference import issue_document_table


def _sync_sections_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/sync-sections"


def _create_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/create"


def _get_bead_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}"


def test_sync_sections_creates_postgres_issues(client, db, repo, make_spec_doc, make_section):
    doc = make_spec_doc()
    s1 = make_section(doc)
    s2 = make_section(doc)
    s1.position, s2.position = 0, 1
    db.flush()

    resp = client.post(_sync_sections_url(repo), json={"document_id": str(doc.id)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["synced"] == 2

    # One Issue per section, external_ref == section id, section linked to its issue.
    i1 = db.query(Issue).filter_by(repository_id=repo.id, external_ref=str(s1.id)).one()
    i2 = db.query(Issue).filter_by(repository_id=repo.id, external_ref=str(s2.id)).one()
    db.refresh(s1)
    db.refresh(s2)
    assert s1.linked_issue_id == i1.id
    assert s2.linked_issue_id == i2.id
    # Sequential blocking edge: second section's issue depends on the first.
    assert (
        db.query(IssueDependency)
        .filter_by(issue_id=i2.id, depends_on_issue_id=i1.id, type="blocks")
        .count()
        == 1
    )

    # Idempotent: re-running doesn't create duplicates.
    resp2 = client.post(_sync_sections_url(repo), json={"document_id": str(doc.id)})
    assert resp2.status_code == 200, resp2.text
    assert all(r["status"] == "already_synced" for r in resp2.json()["beads"])
    assert db.query(Issue).filter_by(repository_id=repo.id, external_ref=str(s1.id)).count() == 1


def test_create_bead_creates_postgres_issue(client, db, repo):
    resp = client.post(
        _create_url(repo),
        json={"title": "discovered bug", "description": "found while working", "bead_type": "bug", "priority": 1},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    issue = db.get(Issue, __import__("uuid").UUID(body["issue_id"]))
    assert issue is not None
    assert issue.title == "discovered bug"
    assert issue.type == "bug"
    assert issue.priority.value == "high"
    assert issue.status == "open"


def test_create_bead_with_parent_records_parent_edge(client, db, repo, make_issue):
    parent = make_issue(external_ref="bd-parent5")
    db.flush()
    resp = client.post(
        _create_url(repo),
        json={"title": "child", "parent_bead_id": "bd-parent5"},
    )
    assert resp.status_code == 200, resp.text
    import uuid

    child_id = uuid.UUID(resp.json()["issue_id"])
    assert (
        db.query(IssueDependency)
        .filter_by(issue_id=child_id, depends_on_issue_id=parent.id, type="parent")
        .count()
        == 1
    )


def test_get_bead_returns_postgres_issue(client, db, repo, make_issue):
    issue = make_issue(external_ref="bd-detail")
    db.flush()
    resp = client.get(_get_bead_url(repo, "bd-detail"))
    assert resp.status_code == 200, resp.text
    bead = resp.json()["bead"]
    assert bead["issue_number"] == issue.number
    assert bead["issue_id"] == str(issue.id)
    assert bead["status"] == "open"


def test_get_bead_unknown_404(client, repo):
    resp = client.get(_get_bead_url(repo, "bd-does-not-exist"))
    assert resp.status_code == 404, resp.text


# ── regressions from the P5 adversarial review ───────────────────────────────


def test_sync_sections_links_issue_to_document(client, db, repo, make_spec_doc, make_section):
    """CRITICAL regression: the section-issue must be in issue_document_table so the agent
    context resolver (which joins it) sees the spec — otherwise agents get zero context."""
    doc = make_spec_doc()
    s1 = make_section(doc)
    db.flush()
    resp = client.post(_sync_sections_url(repo), json={"document_id": str(doc.id)})
    assert resp.status_code == 200, resp.text

    issue = db.query(Issue).filter_by(repository_id=repo.id, external_ref=str(s1.id)).one()
    link = db.execute(
        issue_document_table.select().where(
            issue_document_table.c.issue_id == issue.id,
            issue_document_table.c.document_id == doc.id,
        )
    ).first()
    assert link is not None


def test_generate_first_then_sync_reuses_no_duplicate(
    client, db, repo, owner, make_spec_doc, make_section
):
    """HIGH regression: if generate-issues created+linked the section's issue first (no
    external_ref), sync-sections must reuse it (not create a duplicate or clobber the link)."""
    doc = make_spec_doc()
    s1 = make_section(doc)
    db.flush()
    # Simulate generate_issues_from_sections: a linked issue with NO external_ref.
    gen_issue = Issue(
        repository_id=repo.id, number=500100, title=s1.title,
        author_id=owner.id, state=IssueState.OPEN,
    )
    db.add(gen_issue)
    db.flush()
    s1.linked_issue_id = gen_issue.id
    db.execute(issue_document_table.insert().values(issue_id=gen_issue.id, document_id=doc.id))
    db.flush()

    resp = client.post(_sync_sections_url(repo), json={"document_id": str(doc.id)})
    assert resp.status_code == 200, resp.text
    db.refresh(s1)
    assert s1.linked_issue_id == gen_issue.id  # not clobbered
    # No duplicate issue created for this section.
    assert db.query(Issue).filter(Issue.repository_id == repo.id, Issue.title == s1.title).count() == 1


def test_create_bead_invalid_type_falls_back_to_task(client, db, repo):
    resp = client.post(_create_url(repo), json={"title": "x", "bead_type": "message"})
    assert resp.status_code == 200, resp.text
    assert db.get(Issue, uuid.UUID(resp.json()["issue_id"])).type == "task"


def test_patch_bead_close_applies_side_updates(client, db, repo, make_issue, make_user):
    """The close-branch assignee/priority side-updates now write Postgres (was dead Dolt)."""
    bead = "bd-close-side"
    issue = make_issue(external_ref=bead)  # non-spec -> AC gate passes
    user = make_user()
    db.flush()
    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead}"
    resp = client.patch(url, params={"status": "closed", "assignee": user.username, "priority": 1})
    assert resp.status_code == 200, resp.text
    db.refresh(issue)
    assert issue.state.value == "closed"
    assert issue.priority.value == "high"
    assert user in issue.assignees
