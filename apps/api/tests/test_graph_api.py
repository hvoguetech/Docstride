"""Graph query surface — repo-scoped proxy over graph-svc (atlas #625)."""
from __future__ import annotations

from app.core.config import settings
from app.models.workspace import Workspace
from app.services import semantica_ingest


def _ws(db, owner, repo):
    ws = Workspace(name="G WS", slug=f"g-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    return ws


def _url(owner, repo, path):
    return f"/api/v1/repos/{owner.username}/{repo.name}/graph/{path}"


def test_graph_requires_config(client, db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", None)
    assert client.get(_url(owner, repo, "coverage")).status_code == 503   # not configured


def test_graph_coverage_ok(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    calls = {}

    def fake_get(path, params):
        calls.update(path=path, params=params)
        return {"namespace": params["namespace"], "coverage_gaps": {"acs_without_test": 3}}

    monkeypatch.setattr(semantica_ingest, "graph_get", fake_get)
    r = client.get(_url(owner, repo, "coverage"))
    assert r.status_code == 200
    assert calls["path"] == "/coverage"
    assert calls["params"]["namespace"] == f"ws_{ws.id}"          # tenant-scoped


def test_graph_impact_needs_ref(client, db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(semantica_ingest, "graph_get", lambda p, q: {"ok": True})
    assert client.get(_url(owner, repo, "impact")).status_code == 422  # no node ref


def test_graph_dedup_proxy(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(path=p, params=q) or
                                      {"namespace": q["namespace"], "suggestions": [], "count": 0}))
    r = client.get(_url(owner, repo, "dedup"), params={"min_docs": 3})
    assert r.status_code == 200
    assert seen["path"] == "/dedup/suggest"
    assert seen["params"]["min_docs"] == 3
    assert seen["params"]["namespace"] == f"ws_{ws.id}"


def _mk_alias(db, ws, alias_id, canon_id, alias_label="OMS", canon_label="Order Management System"):
    from app.models.term_alias import TermAlias
    a = TermAlias(workspace_id=ws.id, alias_term_id=alias_id, canonical_term_id=canon_id,
                  alias_label=alias_label, canonical_label=canon_label)
    db.add(a); db.flush()
    return a


# ── slice 2 (#637): human-confirm dedup merge ────────────────────────────────

def test_dedup_merge_creates_pending_proposal(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    r = client.post(_url(owner, repo, "dedup/merge"), json={
        "from_id": f"{ns}:term:oms", "into_id": f"{ns}:term:order-management-system",
        "canonical": "Order Management System", "from_label": "OMS"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "dedup_merge" and body["status"] == "pending"
    from app.models.proposal import Proposal
    prop = db.query(Proposal).filter(Proposal.id == body["proposal_id"]).first()
    assert prop is not None
    assert prop.workspace_id == ws.id                       # workspace-scoped for the handler
    assert prop.payload["from_id"] == f"{ns}:term:oms"
    assert prop.payload["namespace"] == ns


def test_dedup_merge_rejects_identical_ids(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.post(_url(owner, repo, "dedup/merge"),
                    json={"from_id": f"ws_{ws.id}:term:x", "into_id": f"ws_{ws.id}:term:x",
                          "canonical": "X"})
    assert r.status_code == 422


def test_accept_dedup_merge_persists_alias_and_calls_graph(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    calls = {}
    from app.services import proposal_apply
    monkeypatch.setattr(proposal_apply.semantica_ingest, "graph_merge",
                        lambda namespace, from_id, into_id, canonical_label: (
                            calls.update(namespace=namespace, from_id=from_id, into_id=into_id,
                                         canonical=canonical_label) or {"repointed": 4, "deleted": 1}))
    pid = client.post(_url(owner, repo, "dedup/merge"), json={
        "from_id": f"{ns}:term:oms", "into_id": f"{ns}:term:order-management-system",
        "canonical": "Order Management System", "from_label": "OMS"}).json()["proposal_id"]

    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted", "reason": "same"})
    assert resp.status_code == 200, resp.text
    enacted = resp.json()["payload"]["_enacted"]
    assert enacted["kind"] == "dedup_merge"
    assert enacted["graph"] == {"repointed": 4, "deleted": 1}
    # the live graph merge was invoked with the right namespaced ids
    assert calls["from_id"] == f"{ns}:term:oms" and calls["into_id"] == f"{ns}:term:order-management-system"
    # the durable alias is persisted (survives reconcile)
    from app.models.term_alias import TermAlias
    alias = db.query(TermAlias).filter(TermAlias.workspace_id == ws.id).one()
    assert alias.alias_term_id == f"{ns}:term:oms"
    assert alias.canonical_label == "Order Management System"


def test_accept_dedup_merge_survives_graph_svc_failure(client, db, owner, repo, monkeypatch):
    """A graph-svc hiccup must NOT roll back the accept — the alias is authoritative + reconcile applies it."""
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    from app.services import proposal_apply

    def _boom(*a, **k):
        raise RuntimeError("graph-svc down")

    monkeypatch.setattr(proposal_apply.semantica_ingest, "graph_merge", _boom)
    pid = client.post(_url(owner, repo, "dedup/merge"), json={
        "from_id": f"{ns}:term:oms", "into_id": f"{ns}:term:oms-full",
        "canonical": "Order Management System"}).json()["proposal_id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted"})
    assert resp.status_code == 200                          # accept still succeeds
    assert resp.json()["payload"]["_enacted"]["graph"]["status"] == "deferred"
    from app.models.term_alias import TermAlias
    assert db.query(TermAlias).filter(TermAlias.workspace_id == ws.id).count() == 1


def test_aliases_list(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    _mk_alias(db, ws, f"{ns}:term:oms", f"{ns}:term:order-management-system")
    r = client.get(_url(owner, repo, "aliases"))
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["aliases"][0]["alias_term_id"] == f"{ns}:term:oms"
    assert body["aliases"][0]["canonical_label"] == "Order Management System"


def test_unmerge_removes_alias(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    _mk_alias(db, ws, f"{ns}:term:oms", f"{ns}:term:order-management-system")
    r = client.delete(_url(owner, repo, f"aliases/{ns}:term:oms"))
    assert r.status_code == 200, r.text
    from app.models.term_alias import TermAlias
    assert db.query(TermAlias).filter(TermAlias.workspace_id == ws.id).count() == 0


def test_unmerge_forbidden_for_agent(client, db, owner, repo, agent_user):
    ws = _ws(db, owner, repo)
    ns = f"ws_{ws.id}"
    _mk_alias(db, ws, f"{ns}:term:oms", f"{ns}:term:order-management-system")
    client.set_user(agent_user)
    r = client.delete(_url(owner, repo, f"aliases/{ns}:term:oms"))
    assert r.status_code == 403


def test_conflicts_proxy_ships_doc_texts(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    # graph-svc doesn't persist doc text, so the proxy must gather + POST it
    monkeypatch.setattr(semantica_ingest, "extract_doc_texts",
                        lambda _db, _wsid: [{"id": f"ws_{ws.id}:d1", "text": "the Order is X"}])
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_post",
                        lambda path, payload: (seen.update(path=path, payload=payload) or
                                               {"namespace": payload["namespace"], "conflicts": [], "count": 0}))
    r = client.get(_url(owner, repo, "conflicts"), params={"min_docs": 3})
    assert r.status_code == 200, r.text
    assert seen["path"] == "/conflict/suggest"
    assert seen["payload"]["namespace"] == f"ws_{ws.id}"
    assert seen["payload"]["min_docs"] == 3
    assert seen["payload"]["documents"][0]["text"] == "the Order is X"


def test_conflicts_requires_graph_config(client, db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", None)
    assert client.get(_url(owner, repo, "conflicts")).status_code == 503


# ── slice 5 (#641): conflict resolution ──────────────────────────────────────

def test_conflict_resolve_creates_pending_proposal(client, db, owner, repo):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    r = client.post(_url(owner, repo, "conflicts/resolve"), json={
        "term_id": f"{ns}:term:order", "label": "Order", "canonical_definition": "A confirmed purchase."})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "conflict_resolution" and body["status"] == "pending"
    from app.models.proposal import Proposal
    prop = db.query(Proposal).filter(Proposal.id == body["proposal_id"]).first()
    assert prop is not None and prop.workspace_id == ws.id
    assert prop.payload["term_id"] == f"{ns}:term:order"


def test_conflict_resolve_requires_definition(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.post(_url(owner, repo, "conflicts/resolve"),
                    json={"term_id": f"ws_{ws.id}:term:x", "canonical_definition": "   "})
    assert r.status_code == 422


def test_accept_conflict_resolution_persists(client, db, owner, repo):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    pid = client.post(_url(owner, repo, "conflicts/resolve"), json={
        "term_id": f"{ns}:term:order", "label": "Order",
        "canonical_definition": "A confirmed purchase."}).json()["proposal_id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted", "reason": "canonical"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["payload"]["_enacted"]["kind"] == "conflict_resolution"
    from app.models.term_resolution import TermResolution
    row = db.query(TermResolution).filter(TermResolution.workspace_id == ws.id).one()
    assert row.term_id == f"{ns}:term:order"
    assert row.canonical_definition == "A confirmed purchase."


def test_conflicts_proxy_passes_resolved(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    from app.models.term_resolution import TermResolution
    db.add(TermResolution(workspace_id=ws.id, term_id=f"{ns}:term:order", label="Order",
                          canonical_definition="x")); db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(semantica_ingest, "extract_doc_texts", lambda _db, _w: [{"id": "d1", "text": "t"}])
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_post",
                        lambda path, payload: (seen.update(payload=payload) or {"conflicts": [], "count": 0}))
    assert client.get(_url(owner, repo, "conflicts")).status_code == 200
    assert seen["payload"]["resolved"] == [f"{ns}:term:order"]      # detection skips resolved terms


def test_resolutions_list_and_unresolve(client, db, owner, repo):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    from app.models.term_resolution import TermResolution
    db.add(TermResolution(workspace_id=ws.id, term_id=f"{ns}:term:order", label="Order",
                          canonical_definition="A confirmed purchase.")); db.flush()
    r = client.get(_url(owner, repo, "conflicts/resolutions"))
    assert r.status_code == 200 and r.json()["count"] == 1
    assert r.json()["resolutions"][0]["canonical_definition"] == "A confirmed purchase."
    d = client.delete(_url(owner, repo, f"conflicts/resolutions/{ns}:term:order"))
    assert d.status_code == 200
    assert db.query(TermResolution).filter(TermResolution.workspace_id == ws.id).count() == 0


def test_unresolve_forbidden_for_agent(client, db, owner, repo, agent_user):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    from app.models.term_resolution import TermResolution
    db.add(TermResolution(workspace_id=ws.id, term_id=f"{ns}:term:order", label="Order",
                          canonical_definition="x")); db.flush()
    client.set_user(agent_user)
    assert client.delete(_url(owner, repo, f"conflicts/resolutions/{ns}:term:order")).status_code == 403


# ── slice 6 (#642): authored term definitions + [[term]] references ───────────

def _wsurl(ws, path):
    return f"/api/v1/workspaces/{ws.slug}/graph/{path}"


def test_term_define_and_lookup(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.post(_wsurl(ws, "terms/define"),
                    json={"label": "OMS", "definition": "Order Management System — owns fulfilment."})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "verified"                       # human author ⇒ verified
    assert body["term_id"] == f"ws_{ws.id}:term:oms"
    lk = client.get(_wsurl(ws, "terms/lookup"), params={"label": "oms"})   # case-insensitive
    assert lk.status_code == 200 and lk.json()["found"] is True
    assert lk.json()["definition"].startswith("Order Management System")


def test_term_lookup_not_found(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.get(_wsurl(ws, "terms/lookup"), params={"label": "Nope"})
    assert r.status_code == 200 and r.json()["found"] is False


def test_term_define_requires_fields(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    assert client.post(_wsurl(ws, "terms/define"), json={"label": "X", "definition": "   "}).status_code == 422


def test_term_list(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    client.post(_wsurl(ws, "terms/define"), json={"label": "OMS", "definition": "d1"})
    r = client.get(_wsurl(ws, "terms"))
    assert r.status_code == 200 and r.json()["count"] == 1
    assert r.json()["terms"][0]["label"] == "OMS"


def test_term_backlinks(client, db, owner, repo):
    from app.models.document import Document, DocumentRevision
    ws = _ws(db, owner, repo)
    doc = Document(workspace_id=ws.id, title="PRD one", author_id=owner.id, readiness="draft")
    db.add(doc); db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="<p></p>",
                           content_text="The [[OMS]] owns fulfilment state.")
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id; db.flush()
    r = client.get(_wsurl(ws, "terms/backlinks"), params={"label": "OMS"})
    assert r.status_code == 200 and r.json()["count"] == 1
    assert r.json()["backlinks"][0]["title"] == "PRD one"


def test_term_delete_and_agent_forbidden(client, db, owner, repo, agent_user):
    ws = _ws(db, owner, repo)
    client.post(_wsurl(ws, "terms/define"), json={"label": "OMS", "definition": "d"})
    tid = f"ws_{ws.id}:term:oms"
    client.set_user(agent_user)
    assert client.delete(_wsurl(ws, f"terms/{tid}")).status_code == 403   # human-only
    client.set_user(owner)
    assert client.delete(_wsurl(ws, f"terms/{tid}")).status_code == 200
    from app.models.term_definition import TermDefinition
    assert db.query(TermDefinition).filter(TermDefinition.workspace_id == ws.id).count() == 0


# ── slice 6b (#643): term-reference impact in the impact-graph feed ───────────

def test_impact_graph_referenced_terms(client, db, owner, repo):
    from app.models.document import Document, DocumentRevision
    ws = _ws(db, owner, repo)
    doc = Document(workspace_id=ws.id, title="PRD", author_id=owner.id, readiness="draft")
    db.add(doc); db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="<p></p>",
                           content_text="The [[OMS]] owns fulfilment; see also [[Undefined Thing]].")
    db.add(rev); db.flush(); doc.current_revision_id = rev.id; db.flush()
    client.post(f"/api/v1/workspaces/{ws.slug}/graph/terms/define",
                json={"label": "OMS", "definition": "Order Management System."})
    r = client.get(f"/api/v1/workspaces/{ws.slug}/documents/{doc.id}/impact-graph")
    assert r.status_code == 200, r.text
    rt = r.json()["referenced_terms"]
    labels = {t["label"] for t in rt}
    assert "OMS" in labels                        # defined term → surfaced as a dependency
    assert "Undefined Thing" not in labels        # undefined [[X]] is a spec cross-link, not a term
    assert next(t for t in rt if t["label"] == "OMS")["status"] == "verified"


# ── workspace-first (#645): workspace Governance unions its repos' proposals ──

def test_ws_proposals_union_includes_repo_scoped(client, db, owner, repo):
    ws = _ws(db, owner, repo)   # sets repo.workspace_id = ws.id
    from app.models.proposal import Proposal
    p = Proposal(repository_id=repo.id, workspace_id=None, kind="decomposition_plan",
                 status="pending", proposed_by=owner.id)
    db.add(p); db.flush()
    r = client.get(f"/api/v1/proposals?workspace_id={ws.id}")
    assert r.status_code == 200
    assert str(p.id) in {x["id"] for x in r.json()}   # a repo's proposal surfaces in the workspace union


# ── workspace-first (#644): glossary quality on the workspace route ───────────

def test_ws_dedup_proxy(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(path=p, params=q) or {"suggestions": [], "count": 0}))
    r = client.get(_wsurl(ws, "dedup"), params={"min_docs": 3})
    assert r.status_code == 200
    assert seen["path"] == "/dedup/suggest"
    assert seen["params"]["namespace"] == f"ws_{ws.id}"
    assert seen["params"]["min_docs"] == 3


def test_ws_dedup_merge_is_workspace_scoped(client, db, owner, repo):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    r = client.post(_wsurl(ws, "dedup/merge"), json={
        "from_id": f"{ns}:term:oms", "into_id": f"{ns}:term:order-management-system",
        "canonical": "Order Management System", "from_label": "OMS"})
    assert r.status_code == 201, r.text
    from app.models.proposal import Proposal
    prop = db.query(Proposal).filter(Proposal.id == r.json()["proposal_id"]).first()
    assert prop.workspace_id == ws.id and prop.repository_id is None   # workspace-scoped proposal
    assert prop.kind == "dedup_merge"


def test_ws_conflicts_passes_resolved(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    from app.models.term_resolution import TermResolution
    db.add(TermResolution(workspace_id=ws.id, term_id=f"{ns}:term:order", label="Order",
                          canonical_definition="x")); db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(semantica_ingest, "extract_doc_texts", lambda _db, _w: [{"id": "d1", "text": "t"}])
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_post",
                        lambda path, payload: (seen.update(payload=payload) or {"conflicts": [], "count": 0}))
    assert client.get(_wsurl(ws, "conflicts")).status_code == 200
    assert seen["payload"]["namespace"] == f"ws_{ws.id}"
    assert seen["payload"]["resolved"] == [f"{ns}:term:order"]


def test_ws_aliases_list_and_unmerge_human_only(client, db, owner, repo, agent_user):
    ws = _ws(db, owner, repo); ns = f"ws_{ws.id}"
    from app.models.term_alias import TermAlias
    db.add(TermAlias(workspace_id=ws.id, alias_term_id=f"{ns}:term:oms",
                     canonical_term_id=f"{ns}:term:order-management-system",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    assert client.get(_wsurl(ws, "aliases")).json()["count"] == 1
    client.set_user(agent_user)
    assert client.delete(_wsurl(ws, f"aliases/{ns}:term:oms")).status_code == 403   # human-only
    client.set_user(owner)
    assert client.delete(_wsurl(ws, f"aliases/{ns}:term:oms")).status_code == 200


def test_graph_impact_by_issue_resolves_node(client, db, owner, repo, make_issue, monkeypatch):
    ws = _ws(db, owner, repo)
    issue = make_issue(); db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(q) or {"impacted_total": 0, "by_type": {}}))
    r = client.get(_url(owner, repo, "impact"), params={"issue_number": issue.number})
    assert r.status_code == 200
    assert seen["node_id"] == f"ws_{ws.id}:{issue.id}"           # friendly ref → namespaced node id


# ── KG quality & governance policy config (#638) ──────────────────────────────

def test_graph_config_defaults(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.get(_wsurl(ws, "config"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["effective"]["dedup_confidence_floor"] == 0.8    # system default (precision-first, #673)
    assert body["effective"]["band_high"] == 0.85
    assert body["workspace_overrides"] == {}                     # nothing set yet


def test_graph_config_update_and_effective(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.put(_wsurl(ws, "config"),
                   json={"dedup_confidence_floor": 0.75, "dedup_jaccard": 0.7, "band_high": 0.9,
                         "dedup_acronym_blocking": False, "reason": "noisy glossary — raise the bar"})
    assert r.status_code == 200, r.text
    eff = r.json()["effective"]
    assert eff["dedup_confidence_floor"] == 0.75 and eff["dedup_jaccard"] == 0.7 and eff["band_high"] == 0.9
    assert eff["dedup_acronym_blocking"] is False
    assert eff["min_docs"] == 2                                  # untouched knob still inherits the default
    assert r.json()["workspace_overrides"]["dedup_confidence_floor"] == 0.75
    # persisted → a fresh GET reflects it
    assert client.get(_wsurl(ws, "config")).json()["effective"]["dedup_confidence_floor"] == 0.75


def test_graph_config_requires_reason(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    assert client.put(_wsurl(ws, "config"), json={"band_high": 0.9}).status_code == 422


def test_graph_config_bounds(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    r = client.put(_wsurl(ws, "config"), json={"dedup_confidence_floor": 1.5, "reason": "x"})
    assert r.status_code == 422


def test_graph_config_band_high_guardrail(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    # band_high below the floors would collapse the needs-review band → rejected.
    r = client.put(_wsurl(ws, "config"), json={"band_high": 0.5, "reason": "oops"})
    assert r.status_code == 422


def test_graph_config_reset_to_default(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    client.put(_wsurl(ws, "config"), json={"dedup_confidence_floor": 0.7, "reason": "lower the bar"})
    r = client.put(_wsurl(ws, "config"), json={"reset_to_default": True, "reason": "back to defaults"})
    assert r.status_code == 200
    assert r.json()["workspace_overrides"] == {}
    assert r.json()["effective"]["dedup_confidence_floor"] == 0.8


def test_graph_config_audit_trail(client, db, owner, repo):
    ws = _ws(db, owner, repo)
    client.put(_wsurl(ws, "config"), json={"dedup_confidence_floor": 0.7, "reason": "tune recall"})
    r = client.get(_wsurl(ws, "config/audit"))
    assert r.status_code == 200
    assert r.json()["count"] == 1
    entry = r.json()["audit"][0]
    assert entry["reason"] == "tune recall"
    assert entry["changes"]["dedup_confidence_floor"]["to"] == 0.7
    assert entry["changed_by_username"] == owner.username


def test_graph_config_edit_owner_only(client, db, owner, repo, agent_user):
    ws = _ws(db, owner, repo)
    client.set_user(agent_user)                                  # not the workspace owner
    assert client.put(_wsurl(ws, "config"), json={"band_high": 0.9, "reason": "x"}).status_code in (403, 404)
    client.set_user(owner)


def test_dedup_scan_honours_policy(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    client.put(_wsurl(ws, "config"),
               json={"dedup_confidence_floor": 0.72, "dedup_jaccard": 0.66, "band_high": 0.9,
                     "dedup_containment_blocking": False, "reason": "policy"})
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(q) or {"suggestions": [], "count": 0}))
    r = client.get(_wsurl(ws, "dedup"))
    assert r.status_code == 200
    assert seen["confidence_floor"] == 0.72 and seen["jaccard"] == 0.66 and seen["band_high"] == 0.9
    assert seen["containment"] is False and seen["acronym"] is True   # toggled vs default
    assert seen["min_docs"] == 2                                       # policy default flows through


def test_conflict_scan_honours_policy(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    client.put(_wsurl(ws, "config"),
               json={"conflict_confidence_floor": 0.8, "band_high": 0.92, "reason": "policy"})
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(semantica_ingest, "extract_doc_texts", lambda d, w: [])
    monkeypatch.setattr(semantica_ingest, "workspace_resolution_ids", lambda d, w: [])
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_post",
                        lambda p, b: (seen.update(b) or {"conflicts": [], "count": 0}))
    r = client.get(_wsurl(ws, "conflicts"))
    assert r.status_code == 200
    assert seen["confidence_floor"] == 0.8 and seen["band_high"] == 0.92
