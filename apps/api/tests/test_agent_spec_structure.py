"""Agent-facing spec-structure authoring (atlas #191).

Agents may DRAFT sections + acceptance criteria via the /agent endpoints, but only while
the spec is still PM-editable (readiness draft/needs_rework) and unlocked. Once a human
approves (-> agent_ready) or locks it, structure is frozen to agents. Humans are not
subject to the readiness gate. Covered here:

* agent creates a section + AC on a draft spec (happy path, persisted),
* readiness gate: agent create is 403 on an approved (agent_ready) spec,
* lock gate: create is 409 on a locked spec (agent and human),
* human bypasses the readiness gate on the same agent endpoint,
* invalid AC category -> 422, and the AC gets a stable ref.
"""

from app.models.document import SpecSection, AcceptanceCriterion


def _sections_url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/documents/{doc_id}/sections"


def _acs_url(owner, repo, section_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/sections/{section_id}/acceptance-criteria"


def test_agent_creates_section_on_draft_spec(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc(readiness="draft")
    client.set_user(agent_user)
    r = client.post(_sections_url(owner, repo, doc.id), json={"title": "Data model", "content": "add cols"})
    assert r.status_code == 201, r.text
    sec_id = r.json()["id"]
    assert db.query(SpecSection).filter(SpecSection.id == sec_id).count() == 1


def test_agent_creates_ac_on_draft_spec_with_ref(client, owner, repo, agent_user, make_spec_doc, make_section, db):
    doc = make_spec_doc(readiness="draft")
    section = make_section(doc)
    client.set_user(agent_user)
    r = client.post(_acs_url(owner, repo, section.id),
                    json={"description": "stamps the revision", "category": "functional"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["ref"]  # stable per-document ref, e.g. "AC-1"
    assert db.query(AcceptanceCriterion).filter(AcceptanceCriterion.id == body["id"]).count() == 1


def test_agent_section_create_blocked_on_approved_spec(client, owner, repo, agent_user, make_spec_doc):
    doc = make_spec_doc(readiness="agent_ready")
    client.set_user(agent_user)
    r = client.post(_sections_url(owner, repo, doc.id), json={"title": "late section"})
    assert r.status_code == 403, r.text
    assert "agent_ready" in r.text


def test_agent_ac_create_blocked_on_approved_spec(client, owner, repo, agent_user, make_spec_doc, make_section):
    doc = make_spec_doc(readiness="agent_ready")
    section = make_section(doc)
    client.set_user(agent_user)
    r = client.post(_acs_url(owner, repo, section.id), json={"description": "late ac"})
    assert r.status_code == 403, r.text


def test_agent_section_create_blocked_on_locked_spec(client, owner, repo, agent_user, make_spec_doc):
    doc = make_spec_doc(readiness="draft", is_locked=True)
    client.set_user(agent_user)
    r = client.post(_sections_url(owner, repo, doc.id), json={"title": "frozen"})
    assert r.status_code == 409, r.text


def test_human_bypasses_readiness_gate_on_agent_endpoint(client, owner, repo, make_spec_doc, db):
    # Default client user is the human owner; the readiness gate applies only to agents.
    doc = make_spec_doc(readiness="agent_ready")
    r = client.post(_sections_url(owner, repo, doc.id), json={"title": "human section"})
    assert r.status_code == 201, r.text


def test_human_still_blocked_by_lock(client, owner, repo, make_spec_doc):
    doc = make_spec_doc(readiness="draft", is_locked=True)
    r = client.post(_sections_url(owner, repo, doc.id), json={"title": "x"})
    assert r.status_code == 409, r.text


def test_invalid_ac_category_rejected(client, owner, repo, agent_user, make_spec_doc, make_section):
    doc = make_spec_doc(readiness="draft")
    section = make_section(doc)
    client.set_user(agent_user)
    r = client.post(_acs_url(owner, repo, section.id),
                    json={"description": "d", "category": "bogus"})
    assert r.status_code == 422, r.text


def test_section_create_404_for_unknown_doc(client, owner, repo, agent_user):
    import uuid
    client.set_user(agent_user)
    r = client.post(_sections_url(owner, repo, uuid.uuid4()), json={"title": "x"})
    assert r.status_code == 404, r.text
