"""AI-PM Phase 1 — proposals governance wrapper + decomposition coverage-gaps query (atlas #361).

Runs against dev Postgres via the client/db fixtures. The proposals table is created by migration
0055; the coverage-gaps query is read-only over existing tables.
"""
from app.models.proposal import Proposal


def test_proposal_defaults_and_persist(db, owner, repo):
    p = Proposal(
        repository_id=repo.id, kind="decomposition_plan",
        rationale="drafted from spec X", proposed_by=owner.id, payload={"stories": 3},
    )
    db.add(p)
    db.flush()
    db.refresh(p)
    assert p.status == "pending"          # stays pending until a human decides
    assert p.decided_by is None and p.decision_reason is None
    assert p.payload == {"stories": 3}
    assert p.kind == "decomposition_plan"


def test_coverage_gaps_lists_unimplemented_sections(
    client, db, owner, repo, make_spec_doc, make_section, make_issue
):
    doc = make_spec_doc()
    s_covered = make_section(doc, title="Covered")
    make_section(doc, title="Gap 1")
    make_section(doc, title="Gap 2")
    issue = make_issue()
    s_covered.linked_issue_id = issue.id   # this section has an implementing issue
    db.flush()

    resp = client.get(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/coverage-gaps"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sections_total"] == 3
    assert body["uncovered_count"] == 2
    assert {g["title"] for g in body["gaps"]} == {"Gap 1", "Gap 2"}  # covered section excluded
