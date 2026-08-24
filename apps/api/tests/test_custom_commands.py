"""First-class custom commands (atlas #677): action types (webhook | prompt | queue), the
member-readable /available listing + /run executor, PATCH update, and the reserved-slug guard.

The prompt action's LLM is stubbed (effective_creds + call_llm) so no live model is hit; the webhook
action's httpx.post is stubbed to a fake 200.
"""

import types

from app.models.command import Command, CommandInvocation
from app.services import command_dispatch, ai_stage_resolver
from app.services import llm as llm_mod


def _commands(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def _mint(client, slug, key="spec_writer"):
    r = client.post(f"/api/v1/workspaces/{slug}/agents/{key}/mint-key", json={})
    assert r.status_code == 201, r.text
    return r.json()["username"]


def _stub_llm(monkeypatch, text="PROMPT RESULT"):
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda *a, **k: types.SimpleNamespace(api_key="k", model="m",
                                                              available=True, provider="anthropic",
                                                              source="test"))
    monkeypatch.setattr(llm_mod, "call_llm", lambda *a, **k: text)


# ── action types: create + run ────────────────────────────────────────────────

def test_create_prompt_command_and_run(client, support_ws, db, monkeypatch):
    _stub_llm(monkeypatch, "Here is your answer.")
    c = client.post(_commands(support_ws.slug), json={
        "slug": "summarize", "title": "Summarize", "action_type": "prompt",
        "prompt_template": "You summarize specs."})
    assert c.status_code == 201, c.text
    assert c.json()["action_type"] == "prompt"

    r = client.post(f"{_commands(support_ws.slug)}/summarize/run", json={"payload": {"input": "a long spec"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "done" and body["result"] == "Here is your answer."
    inv = db.query(CommandInvocation).filter(CommandInvocation.id == body["invocation_id"]).first()
    assert inv is not None and inv.status == "done" and inv.outcome == {"result": "Here is your answer."}


def test_prompt_requires_template(client, support_ws):
    r = client.post(_commands(support_ws.slug), json={
        "slug": "bad", "title": "Bad", "action_type": "prompt"})
    assert r.status_code == 422 and "prompt_template" in r.text


def test_prompt_run_unconfigured_llm_is_502(client, support_ws, monkeypatch):
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda *a, **k: types.SimpleNamespace(api_key=None, model=None,
                                                              available=False, provider=None, source="none"))
    client.post(_commands(support_ws.slug), json={
        "slug": "p2", "title": "P2", "action_type": "prompt", "prompt_template": "x"})
    r = client.post(f"{_commands(support_ws.slug)}/p2/run", json={})
    assert r.status_code == 502 and "not configured" in r.text


def test_create_webhook_command_and_run(client, support_ws, monkeypatch):
    c = client.post(_commands(support_ws.slug), json={
        "slug": "wh", "title": "WH", "action_type": "webhook",
        "endpoint_url": "https://crew.example.com/run"})
    assert c.status_code == 201, c.text
    assert c.json()["action_type"] == "webhook" and c.json()["delivery_mode"] == "push"

    class _Resp:
        status_code = 200
        text = '{"result": "from webhook"}'
        def json(self):
            return {"result": "from webhook"}
    monkeypatch.setattr(command_dispatch.httpx, "post", lambda *a, **k: _Resp())
    r = client.post(f"{_commands(support_ws.slug)}/wh/run", json={"payload": {"input": "hi"}})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "from webhook" and r.json()["status"] == "done"


def test_create_queue_command_and_run(client, support_ws, db):
    agent = _mint(client, support_ws.slug)
    c = client.post(_commands(support_ws.slug), json={
        "slug": "q1", "title": "Q1", "action_type": "queue", "agent_username": agent})
    assert c.status_code == 201, c.text
    r = client.post(f"{_commands(support_ws.slug)}/q1/run", json={"payload": {"input": "go"}})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued" and r.json()["invocation_id"]
    inv = db.query(CommandInvocation).filter(
        CommandInvocation.id == r.json()["invocation_id"]).first()
    assert inv.status == "pending"


# ── back-compat: legacy delivery_mode still works ────────────────────────────

def test_legacy_delivery_mode_push_maps_to_webhook(client, support_ws):
    c = client.post(_commands(support_ws.slug), json={
        "slug": "legacy", "title": "Legacy", "delivery_mode": "push",
        "endpoint_url": "https://x.example.com"})
    assert c.status_code == 201 and c.json()["action_type"] == "webhook"


# ── reserved slugs ────────────────────────────────────────────────────────────

def test_reserved_slug_rejected(client, support_ws):
    r = client.post(_commands(support_ws.slug), json={
        "slug": "refine", "title": "Nope", "action_type": "prompt", "prompt_template": "x"})
    assert r.status_code == 422 and "built-in" in r.text


# ── /available (member-readable, filters) ─────────────────────────────────────

def test_available_filters_disabled_and_hidden(client, support_ws, monkeypatch):
    _stub_llm(monkeypatch)
    client.post(_commands(support_ws.slug), json={
        "slug": "shown", "title": "Shown", "action_type": "prompt", "prompt_template": "x"})
    client.post(_commands(support_ws.slug), json={
        "slug": "hidden", "title": "Hidden", "action_type": "prompt", "prompt_template": "x",
        "show_in_builder": False})
    client.post(_commands(support_ws.slug), json={
        "slug": "off", "title": "Off", "action_type": "prompt", "prompt_template": "x"})
    client.patch(f"{_commands(support_ws.slug)}/off", json={"enabled": False})

    rows = client.get(f"{_commands(support_ws.slug)}/available").json()
    slugs = {r["slug"] for r in rows}
    assert "shown" in slugs and "hidden" not in slugs and "off" not in slugs
    assert all("prompt_template" not in r for r in rows)  # no secrets/templates exposed


def test_available_requires_membership(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))   # a user with no role in this workspace
    assert client.get(f"{_commands(support_ws.slug)}/available").status_code == 403
    assert client.post(f"{_commands(support_ws.slug)}/x/run", json={}).status_code == 403


# ── PATCH update (owner) ──────────────────────────────────────────────────────

def test_update_switch_action_webhook_to_prompt(client, support_ws, db):
    client.post(_commands(support_ws.slug), json={
        "slug": "sw", "title": "SW", "action_type": "webhook", "endpoint_url": "https://x.example.com"})
    r = client.patch(f"{_commands(support_ws.slug)}/sw", json={
        "action_type": "prompt", "prompt_template": "now a prompt"})
    assert r.status_code == 200, r.text
    assert r.json()["action_type"] == "prompt"
    row = db.query(Command).filter(Command.slug == "sw",
                                   Command.workspace_id == support_ws.id).first()
    assert row.action_type == "prompt" and row.endpoint_url is None and row.prompt_template == "now a prompt"


def test_run_disabled_command_409(client, support_ws, monkeypatch):
    _stub_llm(monkeypatch)
    client.post(_commands(support_ws.slug), json={
        "slug": "d1", "title": "D1", "action_type": "prompt", "prompt_template": "x"})
    client.patch(f"{_commands(support_ws.slug)}/d1", json={"enabled": False})
    assert client.post(f"{_commands(support_ws.slug)}/d1/run", json={}).status_code == 409
