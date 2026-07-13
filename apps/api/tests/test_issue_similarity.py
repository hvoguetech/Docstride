"""Similar-issue detection (#204 P1) — embeddings-first, suggest-only.

The real embed provider (llm_router.embed → OpenAI) is monkeypatched to a deterministic
topic vector so cosine nearest-neighbor is verifiable offline: 'login' issues embed
identically (similarity 1.0), 'dark' embeds orthogonally (0.0). Also covers fail-open
(no embed key → empty, no error) and the endpoints.

Real-Postgres savepoint harness (conftest.py); needs schema >= migration 0036 (pgvector).
"""

import pytest

from app.services import issue_similarity
from app.models.issue_embedding import IssueEmbedding


def _fake_embed(text):
    """Deterministic topic vector: login vs dark vs other are mutually orthogonal."""
    v = [0.0] * 1536
    t = (text or "").lower()
    if "login" in t:
        v[0] = 1.0
    elif "dark" in t:
        v[1] = 1.0
    else:
        v[2] = 1.0
    return v


@pytest.fixture
def embed_on(monkeypatch):
    monkeypatch.setattr("app.services.llm_router.embed", _fake_embed)


def _base(repo, n=None):
    b = f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues"
    return f"{b}/{n}" if n is not None else b


def _issue(db, make_issue, title, body=None):
    iss = make_issue()
    iss.title = title
    iss.body = body
    db.flush()
    return iss


# ── service ───────────────────────────────────────────────────────────────────


def test_embed_issue_stores_then_skips_unchanged(embed_on, db, repo, make_issue):
    iss = _issue(db, make_issue, "Login is broken")
    row = issue_similarity.embed_issue(db, iss)
    assert row.embedding is not None and row.embedding_model
    first_hash = row.content_hash
    # unchanged → same row, no re-embed churn
    row2 = issue_similarity.embed_issue(db, iss)
    assert row2.id == row.id and row2.content_hash == first_hash
    assert db.query(IssueEmbedding).filter(IssueEmbedding.issue_id == iss.id).count() == 1


def test_similar_finds_same_topic_excludes_unrelated(embed_on, db, repo, make_issue):
    a = _issue(db, make_issue, "Login is broken")
    b = _issue(db, make_issue, "Cannot login to the app")
    c = _issue(db, make_issue, "Add dark mode")
    for i in (a, b, c):
        issue_similarity.embed_issue(db, i)
    db.flush()

    hits = issue_similarity.similar_to_issue(db, a, min_score=0.75)
    nums = {h["number"] for h in hits}
    assert b.number in nums          # same 'login' topic
    assert c.number not in nums      # 'dark' is orthogonal
    assert a.number not in nums      # never returns itself


def test_fail_open_without_embed_key(monkeypatch, db, repo, make_issue):
    monkeypatch.setattr("app.services.llm_router.embed", lambda text: None)  # no key
    a = _issue(db, make_issue, "Login is broken")
    _issue(db, make_issue, "Cannot login")
    # no error, just empty
    assert issue_similarity.similar_to_issue(db, a) == []


# ── endpoints ───────────────────────────────────────────────────────────────


def test_draft_similar_endpoint(embed_on, client, db, repo, make_issue):
    existing = _issue(db, make_issue, "Login is broken on Safari")
    issue_similarity.embed_issue(db, existing)
    db.flush()

    resp = client.post(f"{_base(repo)}/similar",
                       json={"title": "login fails", "body": "can't sign in", "min_score": 0.75})
    assert resp.status_code == 200, resp.text
    assert existing.number in {s["number"] for s in resp.json()["similar"]}


def test_get_similar_endpoint_and_reembed(embed_on, client, db, repo, make_issue):
    a = _issue(db, make_issue, "Login broken")
    b = _issue(db, make_issue, "login error on submit")
    # backfill embeds all issues in the repo
    rb = client.post(f"{_base(repo)}/reembed")
    assert rb.status_code == 200, rb.text
    assert rb.json()["embedded"] >= 2

    resp = client.get(f"{_base(repo, a.number)}/similar?min_score=0.75")
    assert resp.status_code == 200, resp.text
    assert b.number in {s["number"] for s in resp.json()["similar"]}
