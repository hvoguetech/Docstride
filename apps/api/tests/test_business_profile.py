"""Business-profile grounding (atlas #656): SSRF guard, research/save endpoints (owner/admin), the
workspace→product override resolution, and business-context grounding of the onboard draft + thesis."""

import pytest

from app.api import workspace_scoped as ws_api
from app.models.workspace import Workspace
from app.models.product import Product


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


# ── workspace→product override resolution ───────────────────────────────────────

def test_product_inherits_then_overrides_business_profile(client, db, owner):
    ws = _ws(db, owner)
    ws.business_profile = {"website": "acme.com", "summary": "WS default summary."}; db.flush()
    p = Product(workspace_id=ws.id, name="P", slug="p", created_by=owner.id); db.add(p); db.flush()
    # inherits the workspace default
    got = client.get(f"/api/v1/workspaces/{ws.slug}/products/{p.id}").json()
    assert got["effective_business_profile"]["summary"] == "WS default summary."
    # override at the product level
    up = client.patch(f"/api/v1/workspaces/{ws.slug}/products/{p.id}",
                      json={"business_profile": {"summary": "Product-specific summary."}})
    assert up.status_code == 200, up.text
    assert up.json()["effective_business_profile"]["summary"] == "Product-specific summary."


# ── onboard grounds on the business + drafts a thesis ───────────────────────────

def test_onboard_passes_business_context(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    ws.business_profile = {"website": "acme.com", "summary": "Acme sells widgets."}; db.flush()
    p = Product(workspace_id=ws.id, name="P", slug="p2", created_by=owner.id); db.add(p); db.flush()
    from app.services import product_onboard
    seen = {}
    monkeypatch.setattr(product_onboard, "draft_model",
                        lambda _db, _p, source, business_context=None: (seen.update(biz=business_context) or {"identity": "x"}))
    r = client.post(f"/api/v1/workspaces/{ws.slug}/products/{p.id}/onboard", json={"text": "a product doc"})
    assert r.status_code == 200, r.text
    assert seen["biz"] == "Acme sells widgets."      # effective business summary reached the drafter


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


def test_draft_model_includes_thesis_and_business(db, owner, monkeypatch):
    from app.services import product_onboard, ai_stage_resolver
    ws = _ws(db, owner)
    p = Product(workspace_id=ws.id, name="P", slug="p3", created_by=owner.id); db.add(p); db.flush()

    class _Creds:
        available = True; api_key = "k"; model = "claude-test"
    monkeypatch.setattr(ai_stage_resolver, "effective_creds", lambda *a, **k: _Creds())
    cap = {}
    monkeypatch.setattr(product_onboard, "stream_llm",
                        lambda system, user, **k: (cap.update(user=user) or '{"identity":"i","thesis":"the bet"}'))
    model = product_onboard.draft_model(db, p, "product doc", business_context="Acme sells widgets.")
    assert model["thesis"] == "the bet"
    assert "BUSINESS CONTEXT" in cap["user"] and "Acme sells widgets." in cap["user"]
