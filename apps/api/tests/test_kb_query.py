"""Runtime NL->SQL over the structured project graph (atlas #263).

Covers the safety boundary (validate_sql), the agentic generate->run->refine loop, and the two
surfaces (/kb/ask + the structured router inside /ask). DB-touching bits (catalog/run) are stubbed so
these don't require the kb.* views to exist in the test DB — the views are exercised in prod."""

import pytest

from app.services.kb_query import validate_sql, UnsafeQuery


def test_validate_accepts_kb_select_and_injects_limit():
    out = validate_sql("SELECT author_username, count(*) FROM kb.document_comments GROUP BY 1")
    assert "kb.document_comments" in out.lower()
    assert "limit" in out.lower()               # a bare SELECT gets a LIMIT injected


def test_validate_accepts_cte_over_kb():
    out = validate_sql(
        "WITH t AS (SELECT author_username FROM kb.issue_comments) SELECT count(*) FROM t")
    assert "with" in out.lower()


def test_validate_keeps_existing_limit():
    out = validate_sql("SELECT * FROM kb.issues LIMIT 5")
    assert out.lower().count("limit") == 1


@pytest.mark.parametrize("bad", [
    "SELECT * FROM users",                               # base table outside kb.*
    "SELECT * FROM public.document_comments",            # wrong schema
    "INSERT INTO kb.issues (id) VALUES ('x')",           # write
    "UPDATE kb.issues SET title = 'x'",                  # write
    "DELETE FROM kb.issues",                             # write
    "DROP VIEW kb.issues",                               # ddl
    "SELECT 1; SELECT 2",                                # multiple statements
    "SELECT * FROM kb.issues; DROP VIEW kb.issues",      # piggybacked write
    "",                                                  # empty
])
def test_validate_rejects_unsafe(bad):
    with pytest.raises(UnsafeQuery):
        validate_sql(bad)


def test_answer_generates_runs_and_summarizes(monkeypatch):
    from app.services import kb_query
    from app.services import llm as llm_mod

    monkeypatch.setattr(kb_query, "catalog",
                        lambda db: "kb.document_comments(id, author_username, resolved)")
    monkeypatch.setattr(kb_query, "run", lambda sql, r, w, **k: {
        "sql": sql, "columns": ["author_username", "c"], "rows": [["ana", 12]],
        "row_count": 1, "truncated": False})

    calls = {"n": 0}

    def fake_call(system, user, **k):
        calls["n"] += 1
        return ("SELECT author_username, count(*) c FROM kb.document_comments GROUP BY 1"
                if calls["n"] == 1 else "Ana left 12 comments.")
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    class _R:  # minimal repository stand-in
        id = "repo-1"
        workspace_id = None

    class _C:
        api_key = "k"
        model = "m"

    out = kb_query.answer(None, "how many comments per user?", _R(), creds=_C())
    assert out["row_count"] == 1
    assert "Ana left 12" in out["answer"]
    assert out["sql"].lower().startswith("select")
    assert out["citations"] == ["Project data"]


def test_answer_retries_on_rejected_sql(monkeypatch):
    """A first bad query (non-kb table) is fed back and the model self-corrects."""
    from app.services import kb_query
    from app.services import llm as llm_mod

    monkeypatch.setattr(kb_query, "catalog", lambda db: "kb.issues(id, state)")
    state = {"runs": 0}

    def fake_run(sql, r, w, **k):
        state["runs"] += 1
        if state["runs"] == 1:
            raise kb_query.UnsafeQuery("relation 'users' is not allowed")
        return {"sql": sql, "columns": ["c"], "rows": [[3]], "row_count": 1, "truncated": False}
    monkeypatch.setattr(kb_query, "run", fake_run)

    seq = iter(["SELECT * FROM users",                    # rejected
                "SELECT count(*) c FROM kb.issues",       # corrected
                "There are 3 issues."])                   # summary
    monkeypatch.setattr(llm_mod, "call_llm", lambda s, u, **k: next(seq))

    class _R:
        id = "repo-1"
        workspace_id = None

    class _C:
        api_key = "k"
        model = "m"

    out = kb_query.answer(None, "how many issues?", _R(), creds=_C())
    assert state["runs"] == 2
    assert "3 issues" in out["answer"]


def test_kb_ask_endpoint(client, db, owner, repo, monkeypatch):
    from app.services import ai_stage_resolver

    class _C:
        api_key = "k"
        model = "m"
    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository", lambda *a, **k: _C())
    monkeypatch.setattr("app.services.kb_query.answer", lambda db, q, repository, **k: {
        "answer": "Ana: 12", "sql": "SELECT ...", "columns": ["u", "c"], "rows": [["ana", 12]],
        "row_count": 1, "citations": ["Project data"]})

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/kb/ask",
                    json={"question": "how many comments did ana make?"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["row_count"] == 1 and "Ana" in b["answer"]


def test_ask_routes_structured_question_to_kb(client, db, owner, repo, make_spec_doc, monkeypatch):
    """A 'how many …' question posed at the doc /ask is routed to the structured graph, not RAG."""
    from app.services import ai_stage_resolver

    class _C:
        api_key = "k"
        model = "m"
    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository", lambda *a, **k: _C())

    called = {"n": 0}

    def fake_answer(db, q, repository, **k):
        called["n"] += 1
        return {"answer": "5 unresolved comments", "sql": "SELECT ...", "row_count": 5,
                "citations": ["Project data"]}
    monkeypatch.setattr("app.services.kb_query.answer", fake_answer)

    doc = make_spec_doc()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "how many comments are unresolved?"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b.get("mode") == "data"
    assert called["n"] == 1
    assert "5 unresolved" in b["answer"]
