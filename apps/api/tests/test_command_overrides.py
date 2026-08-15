"""Command overrides — increment 1 (docs/command-overrides-increment-1.md).

An external command can back a built-in capability (/refine): the refine preview dispatches to the
bound command and uses its validated JSON in place of the in-app LLM call. Fail closed — a bound
override that errors or returns invalid JSON surfaces a clear error, never silently the built-in.
"""

import httpx
import pytest

from app.services import capability_contract, capability_override, command_dispatch
from app.models.command import Command, CommandBinding


# ── contract validation (dependency-free) ────────────────────────────────────

def test_contract_valid_refine_normalizes():
    out = capability_contract.validate("refine", {
        "content": "# Spec\n...", "summary": "added rate limiting",
        "questions": [{"prompt": "which tier?", "extra": "ignored"}],
    })
    assert out["content"].startswith("# Spec")
    assert out["summary"] == "added rate limiting"
    assert out["questions"] == [{"prompt": "which tier?"}]  # trimmed to the contract shape


@pytest.mark.parametrize("bad", [
    {},                                    # missing content
    {"content": "   "},                    # blank content
    {"content": "ok", "summary": 5},       # wrong summary type
    {"content": "ok", "questions": [{}]},  # question without a prompt
    ["not", "an", "object"],               # not a dict
])
def test_contract_rejects_bad_shapes(bad):
    with pytest.raises(capability_contract.ContractError):
        capability_contract.validate("refine", bad)


def test_contract_review_and_plan():
    assert set(capability_contract.supported()) >= {"refine", "review", "plan"}
    # review: normalizes severity/detail; rejects a non-list findings
    r = capability_contract.validate("review", {"findings": [{"title": "t", "severity": "nope", "detail": 5}]})
    assert r["findings"][0]["severity"] == "warning" and r["findings"][0]["detail"] == ""
    with pytest.raises(capability_contract.ContractError):
        capability_contract.validate("review", {"findings": "nope"})
    # plan: requires epic.title + stories list
    p = capability_contract.validate("plan", {"epic": {"title": "E"}, "stories": [{"title": "S"}],
                                              "clarifying_questions": ["q?"]})
    assert p["epic"]["title"] == "E" and p["stories"][0]["title"] == "S" and p["clarifying_questions"] == ["q?"]
    with pytest.raises(capability_contract.ContractError):
        capability_contract.validate("plan", {"epic": {}, "stories": []})


# ── override resolution (scope precedence + kill-switch) ─────────────────────

def _push_command(db, ws, slug="ext-refine"):
    cmd = Command(workspace_id=ws.id, slug=slug, title=slug, delivery_mode="push",
                  endpoint_url="https://crew.example/refine")
    db.add(cmd); db.flush()
    return cmd


def test_resolve_precedence_and_kill_switch(db, owner, repo, support_ws, monkeypatch):
    repo.workspace_id = support_ws.id
    db.flush()
    ws_cmd = _push_command(db, support_ws, "ws-refine")
    repo_cmd = _push_command(db, support_ws, "repo-refine")

    # Workspace-default binding only → resolves to it.
    db.add(CommandBinding(workspace_id=support_ws.id, repository_id=None,
                          capability="refine", command_id=ws_cmd.id, enabled=True))
    db.flush()
    assert capability_override.resolve(db, repo, "refine").id == ws_cmd.id

    # Add a repo-scoped binding → it overrides the workspace default.
    repo_binding = CommandBinding(workspace_id=support_ws.id, repository_id=repo.id,
                                  capability="refine", command_id=repo_cmd.id, enabled=True)
    db.add(repo_binding); db.flush()
    assert capability_override.resolve(db, repo, "refine").id == repo_cmd.id

    # Disable the repo binding → falls back to the workspace default.
    repo_binding.enabled = False
    db.flush()
    assert capability_override.resolve(db, repo, "refine").id == ws_cmd.id

    # Kill-switch off → no override at all.
    monkeypatch.setattr(capability_override.settings, "COMMAND_OVERRIDES_ENABLED", False)
    assert capability_override.resolve(db, repo, "refine") is None


def test_resolve_none_without_binding(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    assert capability_override.resolve(db, repo, "refine") is None


# ── end-to-end: the refine preview dispatches to the external command ─────────

class _Resp:
    def __init__(self, payload, status_code=200, text=""):
        self._payload = payload
        self.status_code = status_code
        self.text = text

    def json(self):
        return self._payload


def _refine_url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/refine"


def _bind_refine(db, ws, repo, cmd):
    db.add(CommandBinding(workspace_id=ws.id, repository_id=repo.id, capability="refine",
                          command_id=cmd.id, enabled=True))
    db.flush()


def test_refine_preview_uses_external_override(client, db, owner, repo, support_ws,
                                               make_spec_doc, monkeypatch):
    repo.workspace_id = support_ws.id
    db.flush()
    cmd = _push_command(db, support_ws)
    _bind_refine(db, support_ws, repo, cmd)
    doc = make_spec_doc()

    revised = "# Revised spec\n\nG-1 keep the goal.\n"
    monkeypatch.setattr(command_dispatch.httpx, "post",
                        lambda *a, **k: _Resp({"content": revised, "summary": "did it"}))

    r = client.post(_refine_url(owner, repo, doc),
                    json={"instruction": "add rate limiting", "preview": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "command_override"
    assert body["command"] == cmd.slug
    assert "Revised spec" in body["proposed_body"]


def test_refine_override_invalid_output_422(client, db, owner, repo, support_ws,
                                            make_spec_doc, monkeypatch):
    repo.workspace_id = support_ws.id
    db.flush()
    cmd = _push_command(db, support_ws)
    _bind_refine(db, support_ws, repo, cmd)
    doc = make_spec_doc()

    # Valid JSON but the contract's required 'content' is missing → 422, built-in NOT run.
    monkeypatch.setattr(command_dispatch.httpx, "post",
                        lambda *a, **k: _Resp({"summary": "no content field"}))

    r = client.post(_refine_url(owner, repo, doc),
                    json={"instruction": "x", "preview": True})
    assert r.status_code == 422, r.text
    assert "invalid output" in r.json()["detail"]


def test_refine_override_transport_error_502(client, db, owner, repo, support_ws,
                                             make_spec_doc, monkeypatch):
    repo.workspace_id = support_ws.id
    db.flush()
    cmd = _push_command(db, support_ws)
    _bind_refine(db, support_ws, repo, cmd)
    doc = make_spec_doc()

    monkeypatch.setattr(command_dispatch.httpx, "post",
                        lambda *a, **k: _Resp({"error": "boom"}, status_code=500, text="boom"))

    r = client.post(_refine_url(owner, repo, doc),
                    json={"instruction": "x", "preview": True})
    assert r.status_code == 502, r.text
    assert "External refine workflow failed" in r.json()["detail"]


# ── binding CRUD API (owner-only) ─────────────────────────────────────────────

def _commands(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def test_binding_crud_and_push_requirement(client, db, owner, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    push = _push_command(db, support_ws, "push-cmd")
    pull = Command(workspace_id=support_ws.id, slug="pull-cmd", title="pull",
                   delivery_mode="pull")
    db.add(pull); db.flush()

    # A pull-mode command cannot back a synchronous capability yet → 422.
    r = client.post(f"{_commands(support_ws.slug)}/bindings",
                    json={"capability": "refine", "command_slug": "pull-cmd"})
    assert r.status_code == 422

    # Unknown capability → 422.
    assert client.post(f"{_commands(support_ws.slug)}/bindings",
                       json={"capability": "nope", "command_slug": "push-cmd"}).status_code == 422

    # Push command, repo-scoped → 201.
    r = client.post(f"{_commands(support_ws.slug)}/bindings",
                    json={"capability": "refine", "command_slug": "push-cmd",
                          "repository_id": str(repo.id)})
    assert r.status_code == 201, r.text
    binding_id = r.json()["id"]
    assert r.json()["capability"] == "refine"

    # Upsert (same scope) updates in place rather than 409'ing.
    r2 = client.post(f"{_commands(support_ws.slug)}/bindings",
                     json={"capability": "refine", "command_slug": "push-cmd",
                           "repository_id": str(repo.id), "enabled": False})
    assert r2.status_code == 201
    assert r2.json()["id"] == binding_id

    listing = client.get(f"{_commands(support_ws.slug)}/bindings").json()
    assert any(b["id"] == binding_id for b in listing)

    assert client.delete(f"{_commands(support_ws.slug)}/bindings/{binding_id}").status_code == 204
    assert all(b["id"] != binding_id for b in client.get(f"{_commands(support_ws.slug)}/bindings").json())


def test_capabilities_endpoint_lists_refine(client, support_ws):
    r = client.get(f"{_commands(support_ws.slug)}/capabilities")
    assert r.status_code == 200
    body = r.json()
    assert "refine" in body["overridable"]
    assert "refine" in body["capabilities"]


def test_push_command_needs_no_agent_but_pull_does(client, support_ws, db):
    """Registering an EXTERNAL (push) command needs only a slug + endpoint — no minted agent. A pull
    command still requires one (the crew authenticates with its scoped key)."""
    base = _commands(support_ws.slug)
    r = client.post(base, json={"slug": "ext-push", "title": "Ext", "delivery_mode": "push",
                                "endpoint_url": "https://x.example/run"})
    assert r.status_code == 201, r.text
    assert r.json()["agent_username"] is None and r.json()["delivery_mode"] == "push"
    # pull without an agent → 422
    assert client.post(base, json={"slug": "ext-pull", "title": "P", "delivery_mode": "pull"}).status_code == 422
