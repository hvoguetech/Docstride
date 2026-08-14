"""Track-changes suggestions on PRDs — propose → human-gated accept/reject (atlas #600)."""
from __future__ import annotations

CONTENT = "line one\nline two\nline three\nline four"


def _doc(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def _seed(client, owner, repo, doc, text=CONTENT):
    r = client.post(f"{_doc(owner, repo, doc)}/revisions",
                    json={"content_json": {"type": "doc", "format": "markdown", "source": text},
                          "content_html": text, "content_text": text})
    assert r.status_code == 201, r.text


def _current_text(db, doc):
    from app.models.document import Document, DocumentRevision
    db.expire_all()
    d = db.query(Document).filter(Document.id == doc.id).first()
    return db.query(DocumentRevision).filter(DocumentRevision.id == d.current_revision_id).first().content_text


def test_propose_and_accept_splices_new_revision(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    _seed(client, owner, repo, doc)
    s = client.post(f"{_doc(owner, repo, doc)}/suggestions", json={
        "anchor_text": "line two", "line_start": 2, "line_end": 2,
        "proposed_text": "LINE TWO EDITED", "revision_number": 2, "note": "clearer",
    })
    assert s.status_code == 200, s.text
    sid = s.json()["id"]
    assert s.json()["status"] == "pending"
    assert [x["id"] for x in client.get(f"{_doc(owner, repo, doc)}/suggestions").json()] == [sid]

    acc = client.post(f"{_doc(owner, repo, doc)}/suggestions/{sid}/accept")
    assert acc.status_code == 200, acc.text
    assert acc.json()["status"] == "accepted"
    assert acc.json()["applied_revision_number"] == 3
    assert _current_text(db, doc) == "line one\nLINE TWO EDITED\nline three\nline four"

    # accepting again → 409 (already resolved)
    assert client.post(f"{_doc(owner, repo, doc)}/suggestions/{sid}/accept").status_code == 409


def test_reject_leaves_doc_unchanged(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    _seed(client, owner, repo, doc)
    sid = client.post(f"{_doc(owner, repo, doc)}/suggestions",
                      json={"anchor_text": "line three", "proposed_text": "x"}).json()["id"]
    r = client.post(f"{_doc(owner, repo, doc)}/suggestions/{sid}/reject")
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert _current_text(db, doc) == CONTENT


def test_accept_outdated_anchor_409(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    _seed(client, owner, repo, doc)
    sid = client.post(f"{_doc(owner, repo, doc)}/suggestions",
                      json={"anchor_text": "text that does not exist", "proposed_text": "y"}).json()["id"]
    assert client.post(f"{_doc(owner, repo, doc)}/suggestions/{sid}/accept").status_code == 409


def test_accept_is_human_gated(client, owner, repo, make_spec_doc, agent_user):
    doc = make_spec_doc()
    _seed(client, owner, repo, doc)
    sid = client.post(f"{_doc(owner, repo, doc)}/suggestions",
                      json={"anchor_text": "line one", "proposed_text": "z"}).json()["id"]
    # grant the agent editor rights so it clears write-access and reaches the human gate
    assert client.post(f"{_doc(owner, repo, doc)}/shares",
                       json={"username": agent_user.username, "role": "editor"}).status_code == 201
    client.set_user(agent_user)
    r = client.post(f"{_doc(owner, repo, doc)}/suggestions/{sid}/accept")
    assert r.status_code == 403 and "human" in r.text.lower()
