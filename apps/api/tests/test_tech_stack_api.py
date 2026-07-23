"""Tech Stack Profile REST endpoints (Phase 2a, bead s25.3.1).

Capabilities are auto-derived from services via PROVIDER_CATALOG (s25.8), so the
client sends only providers/services and the server fills capabilities.
"""

WS_FRAGMENT = {
    "providers": {
        "aws": {"services": ["S3", "SQS"]},
        "railway": {"services": ["Postgres", "Redis"]},
    },
}


def _ws_url(slug):
    return f"/api/v1/workspaces/{slug}/tech-stack"


def _repo_url(owner, repo):
    return f"/api/v1/repos/{owner}/{repo}/tech-stack"


# ── workspace scope ─────────────────────────────────────────────────────────

def test_put_and_get_workspace_profile(client, support_ws, owner):
    client.set_user(owner)  # owner of support_ws
    r = client.put(_ws_url(support_ws.slug), json=WS_FRAGMENT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["providers"]["aws"]["services"] == ["S3", "SQS"]
    assert "aws:SQS" in body["palette"] and "railway:Redis" in body["palette"]
    assert "queue" in body["suggested_capabilities"]
    # catalog is exposed so the wizard can pre-populate + derive
    assert "aws" in body["catalog"] and body["catalog"]["aws"]["SQS"] == ["queue"]
    # capabilities are AUTO-DERIVED from the selected services (not client-sent)
    assert "aws:SQS" in body["capabilities"]["queue"]          # aws SQS → queue
    assert "aws:S3" in body["capabilities"]["object_storage"]  # aws S3 → object_storage
    assert "railway:Postgres" in body["capabilities"]["relational_db"]

    g = client.get(_ws_url(support_ws.slug))
    assert g.status_code == 200
    assert "aws:SQS" in g.json()["capabilities"]["queue"]


def test_stacks_stored_and_catalog_exposed(client, support_ws, owner):
    """Application stacks (by category) are stored + the stack catalog is exposed."""
    client.set_user(owner)
    r = client.put(_ws_url(support_ws.slug), json={
        "providers": {"railway": {"services": ["Postgres"]}},
        "stacks": {"backend": ["Java/Spring"], "frontend": ["ReactJS", "Next.js"]},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stacks"]["backend"] == ["Java/Spring"]
    assert body["stacks"]["frontend"] == ["ReactJS", "Next.js"]
    assert "backend" in body["stack_catalog"] and "Java/Spring" in body["stack_catalog"]["backend"]
    assert "railway:Postgres" in body["capabilities"]["relational_db"]  # caps still derive
    g = client.get(_ws_url(support_ws.slug)).json()
    assert g["stacks"]["frontend"] == ["ReactJS", "Next.js"]  # round-trips


def test_extract_from_repo(client, support_ws, owner, monkeypatch):
    """Extract-from-code: manifests fetched via the App → LLM → providers + stacks."""
    client.set_user(owner)
    from app.services import github_install, ai_stage_resolver
    from app.services.connectors import github_api
    from app.services import llm as llm_mod
    from app.services.ai_stage_resolver import StageResolution
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda db, wid, stage: StageResolution(stage=stage, available=True, source="admin",
                                                               provider="anthropic", model="m", api_key="k"))
    monkeypatch.setattr(github_install, "workspace_token", lambda db, wid: ("ghs_tok", "app"))
    monkeypatch.setattr(github_api, "get_file_content",
                        lambda token, o, r, path, **k: '{"dependencies":{"next":"14"}}' if path == "package.json" else None)
    canned = '{"providers": {"railway": {"services": ["Postgres"]}}, "stacks": {"frontend": ["Next.js"]}}'
    monkeypatch.setattr(llm_mod, "call_llm", lambda system, user, model=None, api_key=None: canned)
    r = client.post(f"{_ws_url(support_ws.slug)}/extract", json={"owner": "acme", "repo": "web"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stacks"]["frontend"] == ["Next.js"]
    assert "railway:Postgres" in body["capabilities"]["relational_db"]


def test_extract_returns_empty_without_github(client, support_ws, owner, monkeypatch):
    """No App connection → empty proposal (fail-open), not an error."""
    client.set_user(owner)
    from app.services import github_install, ai_stage_resolver
    from app.services.ai_stage_resolver import StageResolution
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda db, wid, stage: StageResolution(stage=stage, available=True, source="admin",
                                                               provider="anthropic", model="m", api_key="k"))
    monkeypatch.setattr(github_install, "workspace_token", lambda db, wid: None)
    r = client.post(f"{_ws_url(support_ws.slug)}/extract", json={"owner": "acme", "repo": "web"})
    assert r.status_code == 200
    assert r.json()["providers"] == {} and r.json()["stacks"] == {}


def test_workspace_profile_owner_only(client, support_ws, make_user):
    stranger = make_user()
    client.set_user(stranger)
    assert client.get(_ws_url(support_ws.slug)).status_code == 403
    assert client.put(_ws_url(support_ws.slug), json=WS_FRAGMENT).status_code == 403


def test_workspace_not_found(client, owner):
    client.set_user(owner)
    assert client.get(_ws_url("no-such-ws")).status_code == 404


def test_propose_seeds_fragment_from_description(client, support_ws, owner, monkeypatch):
    client.set_user(owner)
    canned = ('{"providers": {"railway": {"services": ["Postgres", "Redis"]}}, '
              '"capabilities": {"cache": ["railway:Redis"]}}')
    from app.services import llm as llm_mod
    from app.services import ai_stage_resolver
    from app.services.ai_stage_resolver import StageResolution
    # Enable creds + stub the LLM call (imported inside propose_fragment from app.services.llm).
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda db, wid, stage: StageResolution(stage=stage, available=True, source="admin",
                                                               provider="anthropic", model="m", api_key="k"))
    monkeypatch.setattr(llm_mod, "call_llm", lambda system, user, model=None, api_key=None: canned)
    r = client.post(f"{_ws_url(support_ws.slug)}/propose", json={"description": "We run on Railway with Postgres and Redis."})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["providers"]["railway"]["services"] == ["Postgres", "Redis"]
    assert "railway:Redis" in body["palette"]


# ── repo scope: override + resolved ─────────────────────────────────────────

def test_repo_override_and_resolved_palette(client, db, repo, owner, support_ws):
    # Link repo → workspace, set the workspace default.
    repo.workspace_id = support_ws.id
    db.flush()
    client.set_user(owner)
    client.put(_ws_url(support_ws.slug), json=WS_FRAGMENT)

    # Repo excludes railway:Redis and adds a search capability.
    override = {
        "add": {"providers": {"aws": {"services": ["OpenSearch"]}},
                "capabilities": {"search": ["aws:OpenSearch"]}},
        "exclude": {"providers": {"railway": {"services": ["Redis"]}}, "capabilities": {}},
    }
    p = client.put(f"{_repo_url(owner.username, repo.name)}/override", json=override)
    assert p.status_code == 200, p.text
    resolved = p.json()
    assert "aws:OpenSearch" in resolved["palette"]           # repo add
    assert "railway:Redis" not in resolved["palette"]         # repo exclude (pruned)
    assert "aws:SQS" in resolved["palette"]                   # workspace default

    # GET resolved reflects the same.
    g = client.get(_repo_url(owner.username, repo.name))
    assert g.status_code == 200
    assert "railway:Redis" not in g.json()["palette"]

    # GET raw override round-trips.
    ov = client.get(f"{_repo_url(owner.username, repo.name)}/override")
    assert ov.status_code == 200
    assert ov.json()["add"]["capabilities"]["search"] == ["aws:OpenSearch"]


def test_resolved_palette_empty_without_profile(client, repo, owner):
    client.set_user(owner)
    g = client.get(_repo_url(owner.username, repo.name))
    assert g.status_code == 200
    assert g.json()["palette"] == []


def test_repo_override_owner_only(client, repo, owner, make_user):
    stranger = make_user()
    client.set_user(stranger)
    url = f"{_repo_url(owner.username, repo.name)}/override"
    assert client.put(url, json={"add": {}, "exclude": {}}).status_code == 403
    assert client.get(url).status_code == 403
