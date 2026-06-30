"""Built-in spec templates endpoint + create-from-template (bead for Notion-inspired #1)."""


def _base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents"


def test_list_templates(client, owner, repo):
    r = client.get(f"{_base(owner, repo)}/templates")
    assert r.status_code == 200, r.text
    keys = {t["key"] for t in r.json()}
    assert {"blank", "feature_spec", "tech_design", "bugfix_spec"}.issubset(keys)
    by_key = {t["key"]: t for t in r.json()}
    assert by_key["blank"]["content"] == ""
    # the feature spec seeds the sections scoring rewards
    fs = by_key["feature_spec"]["content"]
    assert "Acceptance Criteria" in fs and "Out of scope" in fs and "Dependencies" in fs


def test_templates_not_captured_as_doc_id(client, owner, repo):
    # "templates" must hit the list route, not GET /{doc_id} (which would 404).
    r = client.get(f"{_base(owner, repo)}/templates")
    assert r.status_code == 200


def test_create_document_from_template_content(client, owner, repo):
    tmpl = next(t for t in client.get(f"{_base(owner, repo)}/templates").json()
                if t["key"] == "feature_spec")
    content = tmpl["content"].replace("{title}", "Checkout flow")
    r = client.post(_base(owner, repo), json={"title": "Checkout flow", "content_text": content})
    assert r.status_code == 201, r.text
    assert "Acceptance Criteria" in (r.json().get("current_revision") or {}).get("content_text", "")
