"""Builder cross-project spec switcher (atlas #401)."""


def test_builder_specs_lists_spec_with_project_and_category_fields(client, db, owner, repo, make_spec_doc):
    spec = make_spec_doc()

    r = client.get("/api/v1/builder/specs")
    assert r.status_code == 200, r.text
    body = r.json()

    rows = body["specs"]
    matched = [s for s in rows if s["id"] == str(spec.id)]
    assert matched, rows
    row = matched[0]
    # Each row is stamped with its project (so selecting a spec binds the project) …
    assert row["owner"] == owner.username
    assert row["repo"] == repo.name
    # … and carries readiness + a category field (may be None when uncategorized).
    assert "readiness" in row
    assert "category" in row


def test_builder_documents_lists_accessible_docs_with_project(client, db, owner, repo, make_spec_doc):
    """The reference-doc picker source: every doc the user can access, stamped with its project."""
    doc = make_spec_doc()
    r = client.get("/api/v1/builder/documents")
    assert r.status_code == 200, r.text
    rows = r.json()["documents"]
    row = next((x for x in rows if x["id"] == str(doc.id)), None)
    assert row is not None, rows
    assert row["owner"] == owner.username and row["repo"] == repo.name
    assert row["title"]


def test_refine_accepts_reference_from_another_accessible_project(client, db, owner, repo, make_spec_doc, monkeypatch):
    """A reference doc in ANOTHER project the user can access is accepted — references are no longer
    confined to the spec's own project (atlas #401)."""
    from app.models.agent_trace import AgentRun
    from app.services import agent_dispatcher
    # Don't enqueue a real Celery job (needs Redis) — we assert on the seeded run's input.
    monkeypatch.setattr(agent_dispatcher, "get_dispatcher",
                        lambda: type("_D", (), {"dispatch": lambda self, rid: None})())
    from app.models.repository import Repository, RepositoryVisibility
    from app.models.document import Document

    doc = make_spec_doc()  # the spec being refined (in `repo`)
    repo2 = Repository(owner_id=owner.id, name="cross-proj-ref", visibility=RepositoryVisibility.PRIVATE)
    db.add(repo2); db.flush()
    other = Document(repository_id=repo2.id, title="Other project doc", author_id=owner.id, readiness="draft")
    db.add(other); db.flush()

    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/refine",
        json={"instruction": "Fold in the cross-project doc", "reference_document_ids": [str(other.id)]})
    assert r.status_code == 200, r.text
    run = db.query(AgentRun).filter(AgentRun.id == r.json()["run_id"]).first()
    assert run.engine_input["reference_document_ids"] == [str(other.id)]  # cross-project ref kept
