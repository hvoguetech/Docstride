"""Agent-facing spec BODY edits + AC deletion (enhanced spec authoring).

Extends the agent spec-authoring surface (test_agent_spec_structure) with two edits agents
previously couldn't make:

* revise a spec's BODY (POST /agent/documents/{doc_id}/revision) → new revision, doc pointer moves,
* delete an acceptance criterion (DELETE /agent/sections/{sid}/acceptance-criteria/{ac_id}).

Both ride the SAME draft-stage/lock gate as create_spec_section: agents may edit only while the
spec is unapproved (readiness draft/needs_rework) and unlocked; humans bypass the readiness gate
but not the lock.
"""

from app.models.document import AcceptanceCriterion, Document, DocumentRevision


def _revision_url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/documents/{doc_id}/revision"


def _ac_url(owner, repo, section_id, ac_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/sections/{section_id}/acceptance-criteria/{ac_id}"


# ── body revision ───────────────────────────────────────────────────────────

def test_agent_revises_body_on_draft_spec(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc(readiness="draft")
    client.set_user(agent_user)
    r = client.post(_revision_url(owner, repo, doc.id),
                    json={"content_text": "## Goals\nShip it", "summary": "flesh out goals"})
    assert r.status_code == 201, r.text
    assert r.json()["revision_number"] == 2

    db.refresh(doc)
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert rev.revision_number == 2
    assert rev.content_text == "## Goals\nShip it"
    assert rev.editor_id == agent_user.id  # authored by the agent


def test_agent_body_revision_blocked_on_approved_spec(client, owner, repo, agent_user, make_spec_doc):
    doc = make_spec_doc(readiness="agent_ready")
    client.set_user(agent_user)
    r = client.post(_revision_url(owner, repo, doc.id), json={"content_text": "sneaky edit"})
    assert r.status_code == 403, r.text
    assert "agent_ready" in r.text


def test_agent_body_revision_blocked_on_locked_spec(client, owner, repo, agent_user, make_spec_doc):
    doc = make_spec_doc(readiness="draft", is_locked=True)
    client.set_user(agent_user)
    r = client.post(_revision_url(owner, repo, doc.id), json={"content_text": "x"})
    assert r.status_code == 409, r.text


def test_human_bypasses_readiness_gate_on_body_revision(client, owner, repo, make_spec_doc):
    # Default client user is the human owner; the readiness gate applies only to agents.
    doc = make_spec_doc(readiness="agent_ready")
    r = client.post(_revision_url(owner, repo, doc.id), json={"content_text": "human edit"})
    assert r.status_code == 201, r.text


def test_body_revision_404_for_unknown_doc(client, owner, repo, agent_user):
    import uuid
    client.set_user(agent_user)
    r = client.post(_revision_url(owner, repo, uuid.uuid4()), json={"content_text": "x"})
    assert r.status_code == 404, r.text


def test_empty_body_rejected(client, owner, repo, agent_user, make_spec_doc):
    doc = make_spec_doc(readiness="draft")
    client.set_user(agent_user)
    r = client.post(_revision_url(owner, repo, doc.id), json={"content_text": ""})
    assert r.status_code == 422, r.text  # content_text min_length=1


# ── AC deletion ─────────────────────────────────────────────────────────────

def test_agent_deletes_ac_on_draft_spec(client, owner, repo, agent_user, make_spec_doc, make_section, make_ac, db):
    doc = make_spec_doc(readiness="draft")
    section = make_section(doc)
    ac = make_ac(section)
    ac_id = ac.id
    client.set_user(agent_user)
    r = client.delete(_ac_url(owner, repo, section.id, ac_id))
    assert r.status_code == 204, r.text
    assert db.query(AcceptanceCriterion).filter(AcceptanceCriterion.id == ac_id).count() == 0


def test_agent_ac_delete_blocked_on_approved_spec(client, owner, repo, agent_user, make_spec_doc, make_section, make_ac, db):
    doc = make_spec_doc(readiness="agent_ready")
    section = make_section(doc)
    ac = make_ac(section)
    client.set_user(agent_user)
    r = client.delete(_ac_url(owner, repo, section.id, ac.id))
    assert r.status_code == 403, r.text
    assert db.query(AcceptanceCriterion).filter(AcceptanceCriterion.id == ac.id).count() == 1  # untouched


def test_agent_ac_delete_blocked_on_locked_spec(client, owner, repo, agent_user, make_spec_doc, make_section, make_ac):
    doc = make_spec_doc(readiness="draft", is_locked=True)
    section = make_section(doc)
    ac = make_ac(section)
    client.set_user(agent_user)
    r = client.delete(_ac_url(owner, repo, section.id, ac.id))
    assert r.status_code == 409, r.text


def test_ac_delete_404_for_unknown_ac(client, owner, repo, agent_user, make_spec_doc, make_section):
    import uuid
    doc = make_spec_doc(readiness="draft")
    section = make_section(doc)
    client.set_user(agent_user)
    r = client.delete(_ac_url(owner, repo, section.id, uuid.uuid4()))
    assert r.status_code == 404, r.text
