"""GET/POST …/ac-attribution-suggestions — derive AC→issue attribution from PR evidence
(atlas #361, #1). An AC whose evidence PR maps (via LinkedPullRequest) to a single issue
differing from its current attribution is proposed; applying writes linked_issue_id."""

from app.models.document import SpecSection, AcceptanceCriterion, ACStatus
from app.models.linked_pr import LinkedPullRequest


def _pr(db, repo, issue, number):
    db.add(LinkedPullRequest(
        issue_id=issue.id, repository_id=repo.id, github_pr_number=number,
        github_pr_url=f"https://github.com/o/r/pull/{number}", title="t", state="merged",
    ))
    db.flush()


def _ac(db, section, ref, evidence, pos=0):
    ac = AcceptanceCriterion(
        section_id=section.id, ref=ref, description=f"c {ref}",
        status=ACStatus.met, evidence=evidence, position=pos,
    )
    db.add(ac); db.flush()
    return ac


def test_suggests_and_applies_from_pr_evidence(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    section_issue = make_issue()
    sec.linked_issue_id = section_issue.id          # section's default attribution
    pr_issue = make_issue()                          # the PR (evidence) resolved a DIFFERENT issue
    _pr(db, repo, pr_issue, 17)
    ac = _ac(db, sec, "AC-1", "done in https://github.com/o/r/pull/17")
    db.flush()

    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    r = client.get(base).json()
    assert r["count"] == 1
    s = r["suggestions"][0]
    assert s["ac_ref"] == "AC-1" and s["pr_number"] == 17 and s["source"] == "pr_url"
    assert s["current_issue_number"] == section_issue.number
    assert s["suggested_issue_number"] == pr_issue.number

    ap = client.post(f"{base}/apply", json={}).json()
    assert ap["count"] == 1
    db.refresh(ac)
    assert str(ac.linked_issue_id) == str(pr_issue.id)

    # Re-running now yields nothing: evidence agrees with the attribution.
    assert client.get(base).json()["count"] == 0


def test_no_suggestion_when_evidence_matches_current(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    issue = make_issue()
    sec.linked_issue_id = issue.id
    _pr(db, repo, issue, 5)                           # PR resolves the SAME issue as the section
    _ac(db, sec, "AC-1", "https://github.com/o/r/pull/5")
    db.flush()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    assert client.get(base).json()["count"] == 0


def test_ambiguous_pr_is_skipped(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    a, b = make_issue(), make_issue()
    _pr(db, repo, a, 9); _pr(db, repo, b, 9)          # PR #9 linked to two issues → ambiguous
    _ac(db, sec, "AC-1", "https://github.com/o/r/pull/9")
    db.flush()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    assert client.get(base).json()["count"] == 0


def _two_section_doc(db, make_spec_doc, make_issue):
    """A doc with two sections linked to two different issues (→ 2 candidate issues), and one
    AC in the first section. Returns (doc, secA, issueA, issueB, ac)."""
    doc = make_spec_doc()
    a_sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    b_sec = SpecSection(document_id=doc.id, title="Billing", content="", position=1, level=2)
    db.add_all([a_sec, b_sec]); db.flush()
    issue_a, issue_b = make_issue(), make_issue()
    a_sec.linked_issue_id = issue_a.id
    b_sec.linked_issue_id = issue_b.id
    ac = AcceptanceCriterion(section_id=a_sec.id, ref="AC-1", description="bill the card",
                             status=ACStatus.not_met, position=0)
    db.add(ac); db.flush()
    return doc, a_sec, issue_a, issue_b, ac


def test_semantic_suggests_best_fit_issue(monkeypatch, owner, repo, make_spec_doc, make_issue, db):
    from app.services import ac_attribution
    doc, a_sec, issue_a, issue_b, ac = _two_section_doc(db, make_spec_doc, make_issue)

    # Model attributes AC-1 (currently inheriting issue_a) to issue_b instead.
    monkeypatch.setattr(ac_attribution.llm_router, "complete",
                        lambda *a, **k: '{"AC-1": %d}' % issue_b.number)
    out = ac_attribution.suggest_semantic(db, doc, repo)
    assert len(out) == 1
    assert out[0]["source"] == "semantic"
    assert out[0]["current_issue_number"] == issue_a.number
    assert out[0]["suggested_issue_number"] == issue_b.number


def test_semantic_declines_and_ignores_hallucinations(monkeypatch, owner, repo, make_spec_doc, make_issue, db):
    from app.services import ac_attribution
    doc, a_sec, issue_a, issue_b, ac = _two_section_doc(db, make_spec_doc, make_issue)

    # null → declined; a number not in the candidate list → ignored. Either way: no proposal.
    monkeypatch.setattr(ac_attribution.llm_router, "complete", lambda *a, **k: '{"AC-1": null}')
    assert ac_attribution.suggest_semantic(db, doc, repo) == []
    monkeypatch.setattr(ac_attribution.llm_router, "complete", lambda *a, **k: '{"AC-1": 999999}')
    assert ac_attribution.suggest_semantic(db, doc, repo) == []
    # LLM unavailable → empty, no crash.
    monkeypatch.setattr(ac_attribution.llm_router, "complete", lambda *a, **k: None)
    assert ac_attribution.suggest_semantic(db, doc, repo) == []
