"""Participation model P1 (atlas #568): the unified capability resolver + participants endpoint.

Unit tests isolate the three axes (grant / govern / human-agent ceiling + readiness) by stubbing the
grant + engineer lookups; endpoint tests exercise the real path for the repo owner."""

import types

from app.rbac import capabilities


# ── unit: the capability resolver's axis logic ──────────────────────────────────────────────────

def _doc(readiness="draft", locked=False):
    return types.SimpleNamespace(id="d", readiness=readiness, is_locked=locked,
                                 author_id="a", repository_id="r", folder_id=None)


def _user(agent=False):
    return types.SimpleNamespace(id="u", username="x", user_type="agent" if agent else "human")


_REPO = types.SimpleNamespace(id="r", owner_id="o")


def _caps(monkeypatch, *, role="editor", engineer=True, ownadmin=True, user=None, doc=None):
    monkeypatch.setattr(capabilities.doc_access, "effective_role", lambda *a, **k: role)
    monkeypatch.setattr(capabilities, "is_engineer", lambda *a, **k: engineer)
    monkeypatch.setattr(capabilities, "is_owner_admin", lambda *a, **k: ownadmin)
    return capabilities.capabilities_for(None, _REPO, doc or _doc(), "owner", user or _user())


def test_human_engineer_can_govern_and_manage_in_review(monkeypatch):
    caps = _caps(monkeypatch, doc=_doc("in_review"))
    assert {"approve", "request_changes", "waive_ac", "manage_sharing", "delete", "retention"} <= caps
    assert "review" in caps
    assert "edit" not in caps  # in_review is not an editable state


def test_agent_is_barred_from_release_and_manage(monkeypatch):
    # Even with an editor grant and "engineer" true, an AGENT never gets a human-only capability.
    caps = _caps(monkeypatch, doc=_doc("in_review"), user=_user(agent=True))
    assert caps.isdisjoint(capabilities.HUMAN_ONLY)
    assert "review" in caps


def test_agent_can_execute_authoring_in_draft(monkeypatch):
    caps = _caps(monkeypatch, doc=_doc("draft"), user=_user(agent=True))
    assert {"edit", "add_ac", "mark_ac_met", "request_review"} <= caps  # execute is fine
    assert caps.isdisjoint(capabilities.HUMAN_ONLY)                     # release/manage is not


def test_viewer_is_read_only(monkeypatch):
    caps = _caps(monkeypatch, role="viewer")
    assert caps == capabilities.READ
    assert caps.isdisjoint(capabilities.AUTHOR | capabilities.HUMAN_ONLY)


def test_plain_member_without_engineer_cannot_govern(monkeypatch):
    caps = _caps(monkeypatch, engineer=False, ownadmin=False, doc=_doc("in_review"))
    assert "approve" not in caps and "manage_sharing" not in caps
    assert "review" in caps


def test_no_grant_no_capabilities(monkeypatch):
    assert _caps(monkeypatch, role=None) == set()


# ── endpoint: the real path for the repo owner ──────────────────────────────────────────────────

def _url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/participants"


def test_participants_endpoint_owner_capabilities(client, owner, repo, make_spec_doc):
    doc = make_spec_doc(readiness="draft")
    r = client.get(_url(owner, repo, doc))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["me"]["role"] == "editor" and body["me"]["type"] == "human"
    caps = set(body["me"]["capabilities"])
    assert {"view", "query", "comment", "edit", "request_review"} <= caps   # author on a draft
    assert {"manage_sharing", "delete", "sign_off"} <= caps                 # owner ⇒ govern + manage
    assert "approve" not in caps                                            # draft, not in_review
    assert any(p["source"] == "author" for p in body["participants"])


def test_participants_endpoint_approve_only_in_review(client, owner, repo, make_spec_doc):
    doc = make_spec_doc(readiness="in_review")
    caps = set(client.get(_url(owner, repo, doc)).json()["me"]["capabilities"])
    assert {"approve", "request_changes"} <= caps
    assert "edit" not in caps  # in_review is locked to the author for edits
