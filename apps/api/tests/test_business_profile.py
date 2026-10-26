"""Business-profile grounding (atlas #656): SSRF guard, research/save endpoints (owner/admin), the
and glossary seeding from the workspace summary."""

import pytest

from app.api import workspace_scoped as ws_api
from app.models.workspace import Workspace


def _ws(db, owner):
    ws = Workspace(name="BP WS", slug=f"bp-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


# ── SSRF guard ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", ["http://127.0.0.1", "http://10.0.0.1", "http://169.254.169.254",
                                 "http://[::1]", "ftp://example.com", "not a url"])
def test_validate_url_rejects_unsafe(url):
    from app.services.business_profile import _validate_url, BusinessProfileError
    with pytest.raises(BusinessProfileError):
        _validate_url(url)


def test_validate_url_allows_public_ip_literal():
    from app.services.business_profile import _validate_url
    assert _validate_url("http://1.1.1.1").startswith("http://1.1.1.1")


# ── research + save endpoints ───────────────────────────────────────────────────

def test_research_endpoint_owner_ok(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    import app.services.business_profile as bp
    monkeypatch.setattr(bp, "research", lambda _db, ws_id, website: "Acme sells widgets to SMBs.")
    r = client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/research",
                    json={"website": "acme.com"})
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == "Acme sells widgets to SMBs."


def test_research_endpoint_non_manager_403(client, db, owner, make_user, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(ws_api, "get_user_roles", lambda username, slug: [])   # not owner, no admin role
    client.set_user(make_user())
    r = client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/research", json={"website": "x.com"})
    assert r.status_code == 403


def test_superadmin_sets_profile_for_any_workspace(client, db, owner, make_user, monkeypatch):
    """A platform superadmin can set/research a business profile for a workspace they don't belong to (#658)."""
    ws = _ws(db, owner)                       # owned by `owner`
    su = make_user(); su.is_superadmin = True; db.flush()
    client.set_user(su)                       # not a member of ws
    r = client.put(f"/api/v1/workspaces/{ws.slug}/business-profile",
                   json={"website": "acme.com", "summary": "Set by the superadmin."})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(Workspace).filter(Workspace.id == ws.id).first().business_profile["summary"] == "Set by the superadmin."
    import app.services.business_profile as bp
    monkeypatch.setattr(bp, "research", lambda _db, ws_id, website: "Researched by superadmin.")
    rr = client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/research", json={"website": "acme.com"})
    assert rr.status_code == 200 and rr.json()["summary"] == "Researched by superadmin."


def test_put_business_profile_saves(client, db, owner):
    ws = _ws(db, owner)
    r = client.put(f"/api/v1/workspaces/{ws.slug}/business-profile",
                   json={"website": "acme.com", "summary": "Acme does X."})
    assert r.status_code == 200, r.text
    db.expire_all()
    saved = db.query(Workspace).filter(Workspace.id == ws.id).first().business_profile
    assert saved["summary"] == "Acme does X." and saved["website"] == "acme.com"


# ── glossary seeding ────────────────────────────────────────────────────────────

def test_seed_glossary_creates_suggested_terms(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    ws.business_profile = {"website": "acme.com", "summary": "Acme runs an OMS for SMB retailers."}; db.flush()
    import app.services.business_profile as bp
    monkeypatch.setattr(bp, "extract_glossary_terms",
                        lambda _db, ws_id, summary: [{"term": "OMS", "definition": "Order Management System."},
                                                     {"term": "SMB retailers", "definition": "Small/medium retailers."}])
    r = client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/seed-glossary", json={})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2
    from app.models.term_definition import TermDefinition
    rows = db.query(TermDefinition).filter(TermDefinition.workspace_id == ws.id).all()
    assert {"OMS", "SMB retailers"} <= {x.label for x in rows}
    assert all(x.status == "suggested" for x in rows)   # AI-derived → suggested, human verifies


def test_seed_glossary_needs_a_summary(client, db, owner):
    ws = _ws(db, owner)
    assert client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/seed-glossary", json={}).status_code == 400


def test_seed_glossary_never_clobbers_verified(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    from app.models.term_definition import TermDefinition
    from app.services import semantica_ingest
    tid = semantica_ingest.term_id_for(str(ws.id), "OMS")
    db.add(TermDefinition(workspace_id=ws.id, term_id=tid, label="OMS",
                          definition="Human def.", status="verified", authored_by=owner.id)); db.flush()
    import app.services.business_profile as bp
    monkeypatch.setattr(bp, "extract_glossary_terms",
                        lambda _db, ws_id, summary: [{"term": "OMS", "definition": "AI def (must not clobber)."}])
    r = client.post(f"/api/v1/workspaces/{ws.slug}/business-profile/seed-glossary",
                    json={"summary": "Acme uses an OMS."})
    assert r.status_code == 200
    db.expire_all()
    d = db.query(TermDefinition).filter(TermDefinition.workspace_id == ws.id, TermDefinition.term_id == tid).first()
    assert d.definition == "Human def." and d.status == "verified"


