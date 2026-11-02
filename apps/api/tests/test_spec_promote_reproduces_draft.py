"""/spec fidelity (Option A): when the assistant already drafted the spec structure in the chat,
promote must PIN the spec_writer to reproduce that draft — not re-derive a different spec. We assert
on the seeded run's prompt (the dispatcher is stubbed so nothing actually runs)."""

from app.services import agent_dispatcher
from app.models.agent_trace import AgentRun

# A realistic assistant "spec structure" turn — multiple headings + sections, comfortably substantial.
SPEC = (
    "# Billing Spec\n\n"
    "## Overview\nBill workspace members monthly with usage-based add-ons and clean proration.\n\n"
    "## Requirements\n- Recurring invoicing\n- Tax calculation per region\n- Refunds and credits\n"
    "- Dunning for failed charges\n\n"
    "## Acceptance Criteria\n1. An invoice is generated on the billing anchor date\n"
    "2. Regional tax is applied and shown as a line item\n3. A failed charge triggers a retry schedule\n"
)


def _stub_dispatcher(monkeypatch):
    monkeypatch.setattr(agent_dispatcher, "get_dispatcher",
                        lambda: type("_D", (), {"dispatch": lambda self, rid: None})())


def _run_for(db, run_id) -> AgentRun:
    return db.query(AgentRun).filter(AgentRun.id == run_id).first()


def test_spec_reproduces_the_assistant_draft(client, owner, support_ws, db, monkeypatch):
    _stub_dispatcher(monkeypatch)
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={"title": "Billing"}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "draft a billing spec"})
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"role": "assistant", "content": SPEC})

    r = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={"draft": True})
    assert r.status_code == 200, r.text
    prompt = _run_for(db, r.json()["run_id"]).engine_input["prompt"]
    # the assistant's draft is the primary structure (c5219233: and the whole conversation still counts)
    assert "Use the draft as the primary structure and wording" in prompt
    assert "=== ASSISTANT DRAFT (primary structure for the part it covers) ===" in prompt
    assert "=== FULL CONVERSATION" in prompt
    assert "## Acceptance Criteria" in prompt
    assert "Regional tax is applied" in prompt


def test_spec_falls_back_to_synthesis_without_a_draft(client, owner, support_ws, db, monkeypatch):
    """No spec-like assistant turn → keep the original 'turn the conversation into a spec' behavior."""
    _stub_dispatcher(monkeypatch)
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "we need billing"})
    client.post(f"/api/v1/chat-sessions/{sid}/messages",
                json={"role": "assistant", "content": "Sure — what billing model do you have in mind?"})

    r = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={"draft": True})
    prompt = _run_for(db, r.json()["run_id"]).engine_input["prompt"]
    assert "Reproduce it FAITHFULLY" not in prompt
    assert "well-structured product specification" in prompt


def test_explicit_instruction_still_redrafts(client, owner, support_ws, db, monkeypatch):
    """An explicit /spec instruction means the user wants a change — re-draft, don't pin to the draft."""
    _stub_dispatcher(monkeypatch)
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "draft"})
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"role": "assistant", "content": SPEC})

    r = client.post(f"/api/v1/chat-sessions/{sid}/promote",
                    json={"draft": True, "instruction": "focus on multi-currency"})
    prompt = _run_for(db, r.json()["run_id"]).engine_input["prompt"]
    assert "focus on multi-currency" in prompt
    assert "Reproduce it FAITHFULLY" not in prompt


def test_save_as_draft_flags_the_run_to_stage(client, owner, support_ws, db, monkeypatch):
    """'Save as draft' (/spec staged) → the spec_writer run carries stage=True so it lands in the draft
    slot instead of auto-applying to live. Default promote does not stage."""
    _stub_dispatcher(monkeypatch)
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "draft a spec"})

    staged = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={"draft": True, "stage": True})
    assert staged.status_code == 200, staged.text
    assert _run_for(db, staged.json()["run_id"]).engine_input.get("stage") is True

    sid2 = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid2}/messages", json={"content": "draft a spec"})
    plain = client.post(f"/api/v1/chat-sessions/{sid2}/promote", json={"draft": True})
    assert _run_for(db, plain.json()["run_id"]).engine_input.get("stage") is False
