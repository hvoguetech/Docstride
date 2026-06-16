"""Lock 423 guard on spec STRUCTURE mutators (F16).

A locked spec has its structure frozen: sections and the set/text of acceptance
criteria must not change underneath a working agent. Previously the 423 guard
existed only on revise/revert; these assert it now covers every section and AC
create/update/delete mutator. (AC *status* updates are intentionally NOT gated —
covered separately.)
"""

from app.models.document import ACStatus


def _docs_base(repo, doc):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}"


# ── sections ─────────────────────────────────────────────────────────────────


def test_create_section_blocked_on_locked_doc(client, repo, make_spec_doc):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    resp = client.post(
        f"{_docs_base(repo, doc)}/sections",
        json={"title": "New section", "content": "x"},
    )
    assert resp.status_code == 423, resp.text


def test_update_section_blocked_on_locked_doc(client, repo, make_spec_doc, make_section):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    section = make_section(doc)
    resp = client.patch(
        f"{_docs_base(repo, doc)}/sections/{section.id}",
        json={"title": "Renamed"},
    )
    assert resp.status_code == 423, resp.text


def test_delete_section_blocked_on_locked_doc(client, repo, make_spec_doc, make_section):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    section = make_section(doc)
    resp = client.delete(f"{_docs_base(repo, doc)}/sections/{section.id}")
    assert resp.status_code == 423, resp.text


def test_create_section_allowed_on_unlocked_doc(client, repo, make_spec_doc):
    doc = make_spec_doc(readiness="draft", is_locked=False)
    resp = client.post(
        f"{_docs_base(repo, doc)}/sections",
        json={"title": "New section", "content": "x"},
    )
    assert resp.status_code == 200, resp.text


# ── acceptance criteria ──────────────────────────────────────────────────────


def test_create_ac_blocked_on_locked_doc(client, repo, make_spec_doc, make_section):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    section = make_section(doc)
    resp = client.post(
        f"{_docs_base(repo, doc)}/sections/{section.id}/acceptance-criteria",
        json={"description": "must work", "category": "functional"},
    )
    assert resp.status_code == 423, resp.text


def test_update_ac_blocked_on_locked_doc(
    client, repo, make_spec_doc, make_section, make_ac
):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    section = make_section(doc)
    ac = make_ac(section, status=ACStatus.not_met)
    resp = client.patch(
        f"{_docs_base(repo, doc)}/sections/{section.id}/acceptance-criteria/{ac.id}",
        json={"description": "reworded"},
    )
    assert resp.status_code == 423, resp.text


def test_delete_ac_blocked_on_locked_doc(
    client, repo, make_spec_doc, make_section, make_ac
):
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    section = make_section(doc)
    ac = make_ac(section, status=ACStatus.not_met)
    resp = client.delete(
        f"{_docs_base(repo, doc)}/sections/{section.id}/acceptance-criteria/{ac.id}"
    )
    assert resp.status_code == 423, resp.text


def test_set_ac_status_allowed_on_locked_doc(
    client, repo, make_spec_doc, make_section, make_ac, db
):
    """AC verification must stay open on a locked spec — gating it would make every
    locked spec impossible to close. Recording 'met' with evidence succeeds."""
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    section = make_section(doc)
    ac = make_ac(section, status=ACStatus.not_met)
    resp = client.post(
        f"{_docs_base(repo, doc)}/sections/{section.id}/acceptance-criteria/{ac.id}/status",
        json={"status": "met", "evidence": "https://ci.example/run/7"},
    )
    assert resp.status_code == 200, resp.text
    db.refresh(ac)
    assert ac.status == ACStatus.met
