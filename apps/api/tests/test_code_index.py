"""Semantic code index (atlas #130) — selection/chunking (pure), index_repo, hybrid search.

Embeddings default OFF here (_embed patched to None), so search exercises the FTS path +
RRF fallback — no OpenAI dependency in tests.
"""

import uuid

import pytest

from app.models.workspace import Workspace
from app.models.code_chunk import CodeChunk
from app.services import code_index


# ── pure: selection ──────────────────────────────────────────────────────────

def test_select_files_filters_and_counts_dropped():
    tree = [
        {"path": "app/auth.py", "size": 500},          # keep
        {"path": "web/index.tsx", "size": 500},        # keep
        {"path": "node_modules/x/y.js", "size": 100},  # skip dir
        {"path": "app/huge.py", "size": 999999},        # skip size
        {"path": "README.bin", "size": 100},            # skip ext
        {"path": "bundle.min.js", "size": 100},         # skip suffix
    ]
    picked, dropped = code_index.select_files(tree)
    paths = {p["path"] for p in picked}
    assert paths == {"app/auth.py", "web/index.tsx"}
    assert dropped == 4


def test_select_files_caps_total(monkeypatch):
    monkeypatch.setattr(code_index, "MAX_FILES", 2)
    tree = [{"path": f"a{i}.py", "size": 10} for i in range(5)]
    picked, dropped = code_index.select_files(tree)
    assert len(picked) == 2 and dropped == 3


def test_language_of():
    assert code_index.language_of("x/y.py") == "python"
    assert code_index.language_of("a.tsx") == "typescript"
    assert code_index.language_of("a.bin") is None


# ── pure: chunking ───────────────────────────────────────────────────────────

def test_chunk_file_windows_and_symbol():
    content = "def login():\n" + "\n".join(f"    line{i}" for i in range(80))
    chunks = code_index.chunk_file("auth.py", content)
    assert len(chunks) >= 2                      # >CHUNK_LINES → multiple windows
    assert chunks[0]["symbol"].startswith("def login")
    assert all(c["content"] for c in chunks)


def test_chunk_file_empty():
    assert code_index.chunk_file("x.py", "   ") == []


def test_rrf_merges_rankings():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    # b appears high in both lists → should rank first
    merged = code_index._rrf([[a, b], [b, c]])
    assert merged[0] == b
    assert set(merged) == {a, b, c}


# ── index_repo (github + embed patched) ──────────────────────────────────────

@pytest.fixture
def _linked_repo(db, repo, owner, monkeypatch):
    ws = Workspace(name="WS ci", slug=f"ws-{uuid.uuid4().hex[:6]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.flush()
    monkeypatch.setattr(code_index.github_install, "workspace_token", lambda db, wid: ("tok", "app"))
    monkeypatch.setattr(code_index, "_embed", lambda text: None)  # FTS-only in tests
    return repo


def test_index_repo_creates_chunks_and_skips_unchanged(db, _linked_repo, monkeypatch):
    repo = _linked_repo
    tree = [{"path": "app/auth.py", "size": 300}]
    monkeypatch.setattr(code_index.github_api, "get_repo_tree", lambda *a, **k: tree)
    monkeypatch.setattr(code_index.github_api, "get_file_content",
                        lambda *a, **k: "def login():\n    return authenticate_user()\n")
    s1 = code_index.index_repo(db, repo)
    assert s1["indexed_files"] == 1 and s1["chunks"] >= 1
    n = db.query(CodeChunk).filter(CodeChunk.repository_id == repo.id).count()
    assert n >= 1

    # Re-run with identical content → skipped by file_hash, no new rows.
    s2 = code_index.index_repo(db, repo)
    assert s2["skipped_unchanged"] == 1 and s2["indexed_files"] == 0
    assert db.query(CodeChunk).filter(CodeChunk.repository_id == repo.id).count() == n


def test_index_repo_no_github_is_noop(db, repo, owner, monkeypatch):
    from app.models.workspace import Workspace as W
    ws = W(name="w", slug=f"w-{uuid.uuid4().hex[:6]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id
    db.flush()
    monkeypatch.setattr(code_index.github_install, "workspace_token", lambda db, wid: None)
    assert code_index.index_repo(db, repo)["indexed_files"] == 0


# ── hybrid search (FTS path) ─────────────────────────────────────────────────

def _seed(db, repo, path, content, idx=0):
    c = CodeChunk(repository_id=repo.id, workspace_id=repo.workspace_id, path=path,
                  chunk_index=idx, content=content, file_hash="h", language="python")
    db.add(c); db.flush()
    return c


def test_search_fts_matches_relevant_chunk(db, _linked_repo, monkeypatch):
    repo = _linked_repo
    _seed(db, repo, "auth.py", "def login(): return authenticate the user session token")
    _seed(db, repo, "billing.py", "def refund(): reverse the payment charge amount")
    monkeypatch.setattr(code_index, "_embed", lambda text: None)  # FTS-only
    results = code_index.search(db, query="authenticate login", repository_id=repo.id, limit=5)
    assert results, "expected a match"
    assert results[0]["path"] == "auth.py"


def test_search_empty_query_or_scope():
    assert code_index.search(None, query="", repository_id=uuid.uuid4()) == []