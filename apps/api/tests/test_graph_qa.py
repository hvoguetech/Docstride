"""NL graph Q&A — routing, subject resolution, grounded synthesis, fail-open (atlas #633)."""
from __future__ import annotations

import app.services.llm as llm_mod
from app.core.config import settings
from app.models.workspace import Workspace
from app.services import graph_qa, semantica_ingest


class _Creds:
    api_key = "sk-test"
    model = "claude-x"


def _ws(db, owner, repo):
    ws = Workspace(name="Q WS", slug=f"q-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    return ws


def _fake_llm(routing_json, answer_text="Grounded answer."):
    """Router call gets the routing JSON; the synthesis call gets the answer text."""
    def _fn(system, user, **kw):
        return routing_json if "route a question" in system else answer_text
    return _fn


def test_ask_impact_resolves_and_traverses(db, owner, repo, make_issue, monkeypatch):
    ws = _ws(db, owner, repo)
    issue = make_issue(); db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm(f'{{"intent":"impact","subject":"#{issue.number}"}}'))
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(path=p, params=q) or {"impacted_total": 4, "by_type": {"AC": 4}}))
    res = graph_qa.answer(db, "if we remove this, what's affected?", repo, creds=_Creds())
    assert res["intent"] == "impact"
    assert seen["path"] == "/impact"
    assert seen["params"]["node_id"] == f"ws_{ws.id}:{issue.id}"     # subject → namespaced node id
    assert res["answer"] == "Grounded answer."
    assert res["graph"]["impacted_total"] == 4


def test_ask_provenance_uses_provenance_endpoint(db, owner, repo, make_spec_doc, monkeypatch):
    ws = _ws(db, owner, repo)
    doc = make_spec_doc(); doc.workspace_id = ws.id; db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm(f'{{"intent":"provenance","subject":"{doc.title}"}}'))
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(path=p, params=q) or {"ancestors_total": 2, "ancestors": []}))
    res = graph_qa.answer(db, f"why does {doc.title} exist?", repo, creds=_Creds())
    assert res["intent"] == "provenance"
    assert seen["path"] == "/provenance"
    assert seen["params"]["node_id"] == f"ws_{ws.id}:{doc.id}"


def test_ask_coverage_needs_no_subject(db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm('{"intent":"coverage","subject":""}'))
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get", lambda p, q: (seen.update(path=p) or {"coverage_gaps": {}}))
    res = graph_qa.answer(db, "where are the gaps?", repo, creds=_Creds())
    assert res["intent"] == "coverage" and seen["path"] == "/coverage"


def test_ask_unresolved_subject_skips_traversal(db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm('{"intent":"impact","subject":"nonexistent-zzz"}'))
    called = {"n": 0}
    monkeypatch.setattr(semantica_ingest, "graph_get", lambda p, q: called.update(n=called["n"] + 1) or {})
    res = graph_qa.answer(db, "if we remove nonexistent-zzz, what breaks?", repo, creds=_Creds())
    assert "couldn't find" in res["answer"].lower()
    assert called["n"] == 0                                          # no traversal on an unresolved subject


def test_ask_fail_open_no_creds(db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")

    class _NoKey:
        api_key = None
        model = None

    assert graph_qa.answer(db, "anything", repo, creds=_NoKey())["error"] == "no api key"


def test_ask_fail_open_graph_unconfigured(db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", None)
    assert graph_qa.answer(db, "anything", repo, creds=_Creds())["error"] == "graph not configured"


def test_resolve_subject_token_overlap(db, owner, repo, make_spec_doc):
    """Regression: a subject with filler ("the … spec") must still resolve to a doc whose title lacks
    that literal phrase — via token overlap, not a single ILIKE of the whole string."""
    ws = _ws(db, owner, repo)
    doc = make_spec_doc(); doc.workspace_id = ws.id
    doc.title = "Highlight-to-issue: annotate a document span"
    db.flush()
    node = graph_qa._resolve_subject(db, repo, "the Highlight-to-issue spec")
    assert node and node["kind"] == "Doc" and str(node["uuid"]) == str(doc.id)
