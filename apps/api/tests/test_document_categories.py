"""Document categories: editorial classification (distinct from context_type) + is_template.

Covers built-in visibility, create-with-category (incl. context_type inheritance), the
is_template flag, the category list filter, and the workspace-scoped CRUD with its
human/owner gates and built-in protection.
"""

import uuid

import pytest

from app.models.document import Document
from app.models.document_category import DocumentCategory
from app.models.workspace import Workspace


def _upload(client, o, r, title, text="body", **extra):
    payload = {"title": title, "content_text": text, "content_html": f"<p>{text}</p>", **extra}
    return client.post(f"/api/v1/repos/{o}/{r}/documents", json=payload)


@pytest.fixture()
def names(owner, repo):
    return owner.username, repo.name


# ── visibility + create ────────────────────────────────────────────────────────

def test_builtins_visible_to_repo(client, names):
    o, r = names
    resp = client.get(f"/api/v1/repos/{o}/{r}/document-categories")
    assert resp.status_code == 200, resp.text
    slugs = {c["slug"] for c in resp.json()}
    assert {"architecture", "product-spec", "design-doc"} <= slugs
    assert all(c["is_builtin"] for c in resp.json() if c["workspace_id"] is None)


def test_create_with_category_by_name_and_slug(client, db, repo, names):
    o, r = names
    by_name = _upload(client, o, r, "Arch Doc", category="Architecture")
    assert by_name.status_code == 201, by_name.text
    assert by_name.json()["category_slug"] == "architecture"
    assert by_name.json()["category_name"] == "Architecture"

    by_slug = _upload(client, o, r, "Spec Doc", category="product-spec")
    assert by_slug.json()["category_slug"] == "product-spec"


def test_omitted_context_type_inherits_from_category(client, names):
    o, r = names
    # decision-record's default_context_type is 'decision'
    resp = _upload(client, o, r, "ADR 1", category="decision-record")
    assert resp.status_code == 201, resp.text
    assert resp.json()["category_slug"] == "decision-record"
    assert resp.json()["context_type"] == "decision"


def test_explicit_context_type_wins_over_category_default(client, names):
    o, r = names
    resp = _upload(client, o, r, "ADR 2", category="decision-record", context_type="durable_knowledge")
    assert resp.json()["context_type"] == "durable_knowledge"


def test_is_template_flag(client, names):
    o, r = names
    resp = _upload(client, o, r, "Spec Template", category="product-spec", is_template=True)
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_template"] is True


def test_unknown_category_rejected(client, names):
    o, r = names
    resp = _upload(client, o, r, "Bad Doc", category="does-not-exist")
    assert resp.status_code == 422


def test_list_filtered_by_category(client, names):
    o, r = names
    _upload(client, o, r, "A1", category="architecture")
    _upload(client, o, r, "P1", category="product-spec")
    resp = client.get(f"/api/v1/repos/{o}/{r}/documents", params={"category": "architecture"})
    assert resp.status_code == 200, resp.text
    titles = {d["title"] for d in resp.json()["documents"]}
    assert "A1" in titles and "P1" not in titles


def test_list_filtered_by_is_template(client, names):
    o, r = names
    _upload(client, o, r, "Real", category="product-spec")
    _upload(client, o, r, "Tmpl", category="product-spec", is_template=True)
    resp = client.get(f"/api/v1/repos/{o}/{r}/documents", params={"is_template": "true"})
    titles = {d["title"] for d in resp.json()["documents"]}
    assert "Tmpl" in titles and "Real" not in titles


# ── workspace-scoped CRUD ───────────────────────────────────────────────────────

@pytest.fixture()
def ws_repo(db, repo, owner):
    """Attach the repo to a workspace owned by `owner`."""
    ws = Workspace(name="WS Cat", slug=f"ws-cat-{uuid.uuid4().hex[:8]}", owner_id=owner.id)
    db.add(ws)
    db.flush()
    repo.workspace_id = ws.id
    db.flush()
    return ws


def test_workspace_owner_can_create_and_use_category(client, db, repo, ws_repo, names):
    o, r = names
    create = client.post(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories",
        json={"name": "API Contract", "default_context_type": "decision"},
    )
    assert create.status_code == 201, create.text
    assert create.json()["slug"] == "api-contract"
    assert create.json()["is_builtin"] is False

    # The new workspace category is now usable on a doc in this repo.
    doc = _upload(client, o, r, "Payments API", category="api-contract")
    assert doc.status_code == 201, doc.text
    assert doc.json()["category_slug"] == "api-contract"
    assert doc.json()["context_type"] == "decision"


def test_agent_cannot_manage_categories(client, agent_user, ws_repo):
    client.set_user(agent_user)
    resp = client.post(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories",
        json={"name": "Sneaky"},
    )
    assert resp.status_code == 403


def test_delete_category_nulls_documents(client, db, repo, ws_repo, names):
    o, r = names
    cat = client.post(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories",
        json={"name": "Throwaway"},
    ).json()
    doc_id = _upload(client, o, r, "Uses Throwaway", category="throwaway").json()["id"]

    delete = client.delete(f"/api/v1/workspaces/{ws_repo.slug}/document-categories/{cat['id']}")
    assert delete.status_code == 204, delete.text

    db.expire_all()
    doc = db.query(Document).filter(Document.id == doc_id).first()
    assert doc is not None and doc.category_id is None  # SET NULL, doc survives


def test_cannot_edit_builtin_via_workspace(client, db, ws_repo):
    builtin = db.query(DocumentCategory).filter(
        DocumentCategory.workspace_id.is_(None), DocumentCategory.slug == "architecture"
    ).first()
    resp = client.patch(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories/{builtin.id}",
        json={"name": "Hacked"},
    )
    assert resp.status_code == 404  # built-ins aren't workspace rows → not editable


def test_workspace_admin_can_manage_categories(client, ws_repo, make_user, monkeypatch):
    """A workspace ADMIN (not the owner) can create categories now (atlas #655)."""
    import app.api.document_categories as dc
    admin = make_user()
    monkeypatch.setattr(dc, "get_user_roles",
                        lambda username, slug: ["admin"] if username == admin.username else [])
    client.set_user(admin)
    resp = client.post(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories",
        json={"name": "Runbook", "default_context_type": "durable_knowledge"},
    )
    assert resp.status_code == 201, resp.text


def test_non_admin_non_owner_cannot_manage_categories(client, ws_repo, make_user, monkeypatch):
    """A member without the admin role (and not the owner) is still blocked."""
    import app.api.document_categories as dc
    other = make_user()
    monkeypatch.setattr(dc, "get_user_roles", lambda username, slug: [])
    client.set_user(other)
    resp = client.post(
        f"/api/v1/workspaces/{ws_repo.slug}/document-categories",
        json={"name": "Nope", "default_context_type": "durable_knowledge"},
    )
    assert resp.status_code == 403
