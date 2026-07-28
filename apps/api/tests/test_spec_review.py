"""Advisory spec review (atlas #263 §3): reviewer findings persist, humans resolve (accept/dismiss),
and a dismissed finding won't re-surface. The live-LLM run path isn't exercised here."""


def _review_url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/review"


def test_persist_dedupes_and_respects_dismissals(db, make_spec_doc):
    from app.services.spec_review import _persist
    from app.models.spec_review_finding import SpecReviewFinding
    doc = make_spec_doc()
    findings = [
        {"lens": "security", "severity": "warning", "title": "Password reset skips MFA", "detail": "d"},
        {"lens": "requirements", "severity": "info", "title": "FR-2 not measurable", "detail": "d"},
        {"lens": "security", "severity": "warning", "title": "Password reset skips MFA", "detail": "dup"},
    ]
    rows = _persist(db, doc, str(doc.current_revision_id), findings)
    assert len(rows) == 2  # the duplicate title collapsed

    next(r for r in rows if "MFA" in r.title).status = "dismissed"
    db.flush()
    _persist(db, doc, str(doc.current_revision_id), findings)  # re-run the same review

    all_rows = db.query(SpecReviewFinding).filter(SpecReviewFinding.document_id == doc.id).all()
    assert sum(1 for r in all_rows if r.status == "dismissed") == 1   # kept as the decision record
    assert sum(1 for r in all_rows if r.status == "open") == 1        # only FR-2; the dismissed one is suppressed
    assert all("MFA" not in r.title for r in all_rows if r.status == "open")


def test_list_and_resolve_records_decision(client, owner, repo, make_spec_doc, db):
    from app.services.spec_review import _persist
    doc = make_spec_doc()
    rows = _persist(db, doc, str(doc.current_revision_id),
                    [{"lens": "security", "severity": "warning", "title": "MFA gap", "detail": "x"}])
    fid = str(rows[0].id)
    url = _review_url(owner, repo, doc.id)
    assert any(f["id"] == fid for f in client.get(url).json()["findings"])
    r = client.post(f"{url}/{fid}/resolve", json={"action": "accept", "note": "will add MFA"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted" and r.json()["resolution"] == "will add MFA"
    assert client.post(f"{url}/{fid}/resolve", json={"action": "maybe"}).status_code == 422
