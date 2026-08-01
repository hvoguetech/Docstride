"""Aggregate, type-aware /validate-spec report (atlas #531, epic #530)."""

from app.services import spec_validation


def test_requirement_section_without_ac_is_an_error(db, make_spec_doc, make_section):
    doc = make_spec_doc()
    make_section(doc, title="Partial refunds")   # non-prose → the AC bar applies
    rep = spec_validation.validate_document(db, doc)
    assert rep["passed"] is False
    assert any(f["code"] == "missing_acceptance_criteria" and f["section"] == "Partial refunds"
               for f in rep["errors"])


def test_adding_ac_clears_the_ac_finding(db, make_spec_doc, make_section, make_ac):
    """Isolates the AC dimension: the missing-AC error for a section disappears once it has a
    criterion (independent of the type's structural template)."""
    doc = make_spec_doc()
    sec = make_section(doc, title="Partial refunds")
    before = spec_validation.validate_document(db, doc)
    assert any(f["code"] == "missing_acceptance_criteria" and f["section"] == "Partial refunds"
               for f in before["errors"])
    make_ac(sec)
    after = spec_validation.validate_document(db, doc)
    assert not any(f["code"] == "missing_acceptance_criteria" and f["section"] == "Partial refunds"
                   for f in after["errors"])


def test_prose_sections_are_exempt_from_the_ac_bar(db, make_spec_doc, make_section):
    doc = make_spec_doc()
    make_section(doc, title="Overview")          # prose prefix → exempt from ACs
    rep = spec_validation.validate_document(db, doc)
    assert not any(f["code"] == "missing_acceptance_criteria" for f in rep["errors"])


def test_report_shape_and_severity_taxonomy(db, make_spec_doc, make_section):
    """The report has the typed shape and a consistent severity taxonomy: errors are all
    'error', warnings all 'warning', passed reflects the error count, and AC gaps are
    ERROR-tier attributed to the acceptance_criteria source."""
    doc = make_spec_doc()
    make_section(doc, title="Partial refunds")
    rep = spec_validation.validate_document(db, doc)
    assert set(rep) >= {"document_id", "type", "checked", "passed", "errors", "warnings", "summary"}
    assert all(f["severity"] == "error" for f in rep["errors"])
    assert all(f["severity"] == "warning" for f in rep["warnings"])
    assert rep["passed"] == (len(rep["errors"]) == 0)
    assert any(f["source"] == "acceptance_criteria" for f in rep["errors"])
    assert rep["summary"]["errors"] == len(rep["errors"])


def test_validate_endpoint_returns_the_report(client, db, owner, repo, make_spec_doc, make_section):
    doc = make_spec_doc()
    make_section(doc, title="Partial refunds")
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/validate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["passed"] is False
    assert body["summary"]["errors"] >= 1
