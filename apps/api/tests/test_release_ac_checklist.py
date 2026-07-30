"""GET /releases/{id}/acceptance-criteria — the release AC exit-checklist (atlas #361, step 3).

Scope is derived PRECISELY from the release's issues: Release → issues → the sections those
issues implement → the ACs on those sections. ACs in sections no in-scope issue implements are
NOT counted; ``ready`` is true only when every in-scope AC is met or waived."""

from app.models.document import SpecSection, AcceptanceCriterion, ACStatus
from app.models.release import Release, ReleaseState


def _release(db, repo, owner):
    rel = Release(repository_id=repo.id, name="v1", state=ReleaseState.PLANNED, owner_id=owner.id)
    db.add(rel); db.flush()
    return rel


def _ac(db, section, ref, status=ACStatus.not_met, pos=0):
    ac = AcceptanceCriterion(section_id=section.id, ref=ref, description=f"crit {ref}", status=status, position=pos)
    db.add(ac); db.flush()
    return ac


def test_checklist_scopes_to_release_issues_only(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    in_scope = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    out_scope = SpecSection(document_id=doc.id, title="Billing", content="", position=1, level=2)
    db.add_all([in_scope, out_scope]); db.flush()

    rel = _release(db, repo, owner)
    issue = make_issue()
    issue.release_id = rel.id          # this issue is in the release
    in_scope.linked_issue_id = issue.id
    # out_scope is implemented by an issue NOT in the release
    other = make_issue()
    out_scope.linked_issue_id = other.id
    db.flush()

    _ac(db, in_scope, "AC-1", ACStatus.met, 0)
    _ac(db, in_scope, "AC-2", ACStatus.not_met, 1)
    _ac(db, out_scope, "AC-9", ACStatus.not_met, 0)   # must NOT count — not in release scope

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/releases/{rel.id}/acceptance-criteria").json()
    assert r["summary"]["total"] == 2                 # AC-1 + AC-2 only; AC-9 excluded
    assert r["summary"]["met"] == 1 and r["summary"]["open"] == 1
    assert r["ready"] is False
    refs = [c["ref"] for g in r["groups"] for s in g["sections"] for c in s["criteria"]]
    assert refs == ["AC-1", "AC-2"] and "AC-9" not in refs


def test_checklist_ready_when_all_met_or_waived(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    rel = _release(db, repo, owner)
    issue = make_issue(); issue.release_id = rel.id
    sec.linked_issue_id = issue.id
    db.flush()
    _ac(db, sec, "AC-1", ACStatus.met, 0)
    _ac(db, sec, "AC-2", ACStatus.waived, 1)

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/releases/{rel.id}/acceptance-criteria").json()
    assert r["summary"] == {"total": 2, "met": 1, "waived": 1, "open": 0, "issues_total": 1, "issues_with_criteria": 1}
    assert r["ready"] is True
    # a clean release has no open groups to render
    assert all(g["open_count"] == 0 for g in r["groups"])


def test_checklist_flags_scope_issues_without_criteria(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    rel = _release(db, repo, owner)
    covered = make_issue(); covered.release_id = rel.id
    sec.linked_issue_id = covered.id
    bare = make_issue(); bare.release_id = rel.id     # in scope but implements no AC-bearing section
    db.flush()
    _ac(db, sec, "AC-1", ACStatus.not_met, 0)

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/releases/{rel.id}/acceptance-criteria").json()
    assert r["summary"]["issues_total"] == 2 and r["summary"]["issues_with_criteria"] == 1
    assert [i["issue_id"] for i in r["issues_without_criteria"]] == [str(bare.id)]
