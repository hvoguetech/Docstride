"""Real-time collab: collab-token gating + CRDT snapshot → DocumentRevision (atlas #602)."""
from __future__ import annotations

from app.core.config import settings


def _doc(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_collab_token_gated_by_flag(client, owner, repo, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    # feature off (default) → 403
    monkeypatch.setattr(settings, "COLLAB_EDIT_ENABLED", False)
    assert client.post(f"{_doc(owner, repo, doc)}/collab-token").status_code == 403

    # on + URL configured → mints a token pinned to the doc
    monkeypatch.setattr(settings, "COLLAB_EDIT_ENABLED", True)
    monkeypatch.setattr(settings, "HOCUSPOCUS_URL", "wss://collab.example")
    r = client.post(f"{_doc(owner, repo, doc)}/collab-token")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"] == "wss://collab.example" and body["room"] == str(doc.id)
    from jose import jwt
    claims = jwt.decode(body["token"], settings.JWT_SECRET, algorithms=["HS256"])
    assert claims["type"] == "collab" and claims["doc"] == str(doc.id) and claims["role"] == "editor"


def test_collab_snapshot_creates_revision_then_idempotent(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    md = "# Title\n\nlive edited body"
    r = client.post(f"{_doc(owner, repo, doc)}/collab-snapshot", json={"content_text": md})
    assert r.status_code == 200 and r.json()["status"] == "snapshotted"
    n = r.json()["revision_number"]
    assert n >= 2  # fixture seeded rev 1
    # same content again → skipped, no new revision
    r2 = client.post(f"{_doc(owner, repo, doc)}/collab-snapshot", json={"content_text": md})
    assert r2.json()["status"] == "unchanged" and r2.json()["revision_number"] == n
