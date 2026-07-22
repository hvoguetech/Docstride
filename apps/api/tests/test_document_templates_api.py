"""Document-template authoring API — workspace CRUD (atlas #372)."""


def test_list_returns_all_types_with_defaults(client, support_ws):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/document-templates")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    slugs = {r["category_slug"] for r in body}
    assert {"product-spec", "design-doc", "backend-dev"} <= slugs
    ps = next(r for r in body if r["category_slug"] == "product-spec")
    assert ps["is_override"] is False and ps["scope_used"] == "code"
    assert len(ps["sections"]) >= 4


def test_get_default_then_upsert_then_revert(client, support_ws):
    base = f"/api/v1/workspaces/{support_ws.slug}/document-templates"

    assert client.get(f"{base}/product-spec").json()["is_override"] is False

    md = "## Purpose\nwhy\n\n## Rollout <!-- optional -->\nhow"
    r = client.put(f"{base}/product-spec", json={"body_md": md})
    assert r.status_code == 200, r.text
    row = r.json()
    assert row["scope"] == "workspace"
    assert [s["key"] for s in row["sections"]] == ["purpose", "rollout"]
    assert row["sections"][1]["required"] is False

    got = client.get(f"{base}/product-spec").json()
    assert got["is_override"] is True and got["scope_used"] == "workspace"
    assert [s["title"] for s in got["sections"]] == ["Purpose", "Rollout"]

    assert client.delete(f"{base}/product-spec").status_code == 204
    assert client.get(f"{base}/product-spec").json()["is_override"] is False


def test_upsert_is_human_only(client, support_ws, agent_user):
    base = f"/api/v1/workspaces/{support_ws.slug}/document-templates"
    client.set_user(agent_user)
    r = client.put(f"{base}/design-doc", json={"body_md": "## X\nx"})
    assert r.status_code == 403


def test_upsert_requires_owner(client, support_ws, make_user):
    base = f"/api/v1/workspaces/{support_ws.slug}/document-templates"
    client.set_user(make_user(user_type="human"))   # a human, but not the workspace owner
    r = client.put(f"{base}/design-doc", json={"body_md": "## X\nx"})
    assert r.status_code == 403


def test_delete_missing_override_is_404(client, support_ws):
    base = f"/api/v1/workspaces/{support_ws.slug}/document-templates"
    assert client.delete(f"{base}/runbook").status_code == 404


def test_templates_endpoint_serves_category_skeleton(client, repo):
    """GET /documents/templates?category=X prepends a skeleton scaffolded from the type's
    structure template (atlas #372)."""
    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/templates?category=product-spec"
    r = client.get(url)
    assert r.status_code == 200, r.text
    items = r.json()
    top = items[0]
    assert top["key"].startswith("category:")
    assert "# {title}" in top["content"]                       # title placeholder for client substitution
    assert "## Requirements" in top["content"]                 # a product-spec section heading

    # Without a category, only the plain built-in skeletons (no category: entry).
    r2 = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/templates")
    assert r2.status_code == 200
    assert not any(t["key"].startswith("category:") for t in r2.json())
