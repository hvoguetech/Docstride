"""atlas #355 — issue↔spec link-lifecycle governance.

A designated PRIMARY spec drives the AC close-gate; secondary references are linked for context
but don't gate. set-primary is exclusive (one primary per issue) and stamps a staleness anchor.
With NO primary set, the legacy "every linked doc gates" behavior is preserved (backward-compat).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from sqlalchemy import and_

from app.models.document import ACStatus, DocumentRevision
from app.models.reference import issue_document_table
from app.services import run_lifecycle
from app.services.gate_checker import gate_checker


def _set_primary(db, issue, doc):
    """Directly designate a primary link (mirrors the endpoint) for service-level tests."""
    db.execute(
        issue_document_table.update()
        .where(issue_document_table.c.issue_id == issue.id)
        .values(is_primary=False)
    )
    db.execute(
        issue_document_table.update()
        .where(and_(issue_document_table.c.issue_id == issue.id,
                    issue_document_table.c.document_id == doc.id))
        .values(is_primary=True, linked_revision_id=doc.current_revision_id)
    )
    db.flush()


# ── gate scoping ─────────────────────────────────────────────────────────────

def test_primary_spec_drives_gate_secondary_ignored(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """A secondary reference's unmet AC must NOT block close — only the primary gates."""
    issue = make_issue()
    primary = make_spec_doc(readiness="agent_ready", is_locked=True)
    secondary = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, primary)
    link_issue_doc(issue, secondary)
    _set_primary(db, issue, primary)

    make_ac(make_section(primary), status=ACStatus.met, evidence="https://ci.example/1")
    make_ac(make_section(secondary), status=ACStatus.not_met)  # must be ignored

    result = gate_checker.check_transition(issue, "closed", db)
    assert result["allowed"] is True, result["blockers"]


def test_primary_unmet_blocks_close(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    primary = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, primary)
    _set_primary(db, issue, primary)
    make_ac(make_section(primary), status=ACStatus.not_met)

    result = gate_checker.check_transition(issue, "closed", db)
    assert result["allowed"] is False
    assert "all_acceptance_criteria_met" in {b["condition"] for b in result["blockers"]}


def test_no_primary_falls_back_to_all_docs(
    make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """Backward-compat: with no designated primary, every linked doc still gates."""
    issue = make_issue()
    a = make_spec_doc(readiness="agent_ready", is_locked=True)
    b = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, a)
    link_issue_doc(issue, b)
    make_ac(make_section(a), status=ACStatus.met, evidence="https://ci.example/1")
    make_ac(make_section(b), status=ACStatus.not_met)  # aggregated across all docs → blocks

    result = gate_checker.check_transition(issue, "closed", db)
    assert result["allowed"] is False


# ── resolve_primary_spec preference ──────────────────────────────────────────

def test_resolve_primary_spec_prefers_explicit(make_issue, make_spec_doc, link_issue_doc, db):
    """The explicit primary wins over the legacy oldest-linked-doc heuristic."""
    issue = make_issue()
    older = make_spec_doc()   # created first → legacy heuristic would pick this
    newer = make_spec_doc()
    link_issue_doc(issue, older)
    link_issue_doc(issue, newer)
    _set_primary(db, issue, newer)

    doc_id, rev_id = run_lifecycle.resolve_primary_spec(db, issue)
    assert doc_id == newer.id
    assert rev_id == newer.current_revision_id


# ── endpoints (HTTP) ─────────────────────────────────────────────────────────

def test_set_primary_endpoint_stamps_and_is_exclusive(
    client, owner, repo, make_issue, make_spec_doc, make_section, make_ac, db
):
    issue = make_issue()
    a = make_spec_doc(readiness="agent_ready")
    b = make_spec_doc(readiness="agent_ready")
    make_ac(make_section(a), status=ACStatus.not_met)

    base = f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/documents"

    r = client.put(f"{base}/{a.id}/primary")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_primary"] is True
    assert body["linked_revision_id"] == str(a.current_revision_id)
    assert body["acceptance_total"] == 1 and body["acceptance_not_met"] == 1

    # Designating B primary must clear A (one-primary-per-issue).
    r2 = client.put(f"{base}/{b.id}/primary")
    assert r2.status_code == 200, r2.text

    rows = {
        str(row.document_id): row.is_primary
        for row in db.execute(
            issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)
        ).all()
    }
    assert rows[str(b.id)] is True
    assert rows[str(a.id)] is False


def test_list_marks_primary_and_staleness(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready")
    base = f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/documents"
    assert client.put(f"{base}/{doc.id}/primary").status_code == 200

    # Bump the doc to a new revision → the primary link should now read stale.
    rev2 = DocumentRevision(
        document_id=doc.id, revision_number=2, editor_id=doc.author_id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="", content_text="v2",
    )
    db.add(rev2)
    db.flush()
    doc.current_revision_id = rev2.id
    db.flush()

    r = client.get(base)
    assert r.status_code == 200, r.text
    items = r.json()
    assert len(items) == 1
    assert items[0]["is_primary"] is True
    assert items[0]["spec_is_stale"] is True


def test_link_with_primary_flag(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready")
    base = f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/documents"

    r = client.post(f"{base}/{doc.id}?primary=true")
    assert r.status_code == 200, r.text
    assert r.json()["is_primary"] is True

    row = db.execute(
        issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)
    ).first()
    assert row.is_primary is True
    assert row.linked_revision_id == doc.current_revision_id
