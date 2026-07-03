"""Semantic code index — build + query a hybrid (vector + FTS) index of a repo's source.

Design (atlas #130, Turso-guide pattern on Postgres):
  - fetch the repo tree via the connected GitHub App, select source files (allow-list ext,
    skip vendored/generated, size + count caps — dropped files are logged, not silent),
  - chunk each file into windows with a nearest-symbol heading,
  - embed via llm_router.embed (OpenAI 1536-d; NULL when no key — FTS still works),
  - store CodeChunk rows (file_hash lets reindex skip unchanged files),
  - search() is hybrid: pgvector cosine + Postgres FTS, merged with Reciprocal Rank Fusion.

Fail-open throughout: no GitHub token / no embed key / disabled → best effort, never raise.
The Planner queries this (#131); Graphify (#132) adds the deterministic structural layer.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Optional

from sqlalchemy import text as sa_text

from ..core.database import SessionLocal
from ..models.code_chunk import CodeChunk
from ..models.repository import Repository
from . import github_install
from .connectors import github_api
from .llm_router import embed as _embed
from ..core.config import settings

logger = logging.getLogger(__name__)

# ext → language. The allow-list also IS the selection filter.
LANG_BY_EXT: dict[str, str] = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".ts": "typescript",
    ".tsx": "typescript", ".go": "go", ".rs": "rust", ".java": "java", ".rb": "ruby",
    ".php": "php", ".c": "c", ".h": "c", ".cpp": "cpp", ".cs": "csharp", ".kt": "kotlin",
    ".swift": "swift", ".scala": "scala", ".ex": "elixir", ".exs": "elixir",
    ".md": "markdown", ".sql": "sql", ".sh": "shell",
}
# Path segments that mark vendored / generated / non-source trees.
SKIP_DIR_PARTS = {"node_modules", "dist", "build", ".next", ".venv", "venv", "vendor",
                  "__pycache__", ".git", "target", ".mypy_cache", "coverage", "migrations"}
SKIP_SUFFIXES = (".min.js", ".min.css", ".lock", ".map", ".snap")
MAX_FILE_BYTES = 60_000
MAX_FILES = 400
CHUNK_LINES = 60
CHUNK_OVERLAP = 8
_SYMBOL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|func|function|fn|type|interface|struct|impl|module)\b[^\n(:{]*",
    re.MULTILINE,
)


def language_of(path: str) -> Optional[str]:
    import os
    return LANG_BY_EXT.get(os.path.splitext(path)[1].lower())


def select_files(tree: list[dict]) -> tuple[list[dict], int]:
    """Filter a repo tree to indexable source files. Returns (selected, dropped_count).
    Applies ext allow-list, skip-dir/suffix rules, and per-file size + total-count caps."""
    picked: list[dict] = []
    dropped = 0
    for entry in tree:
        path = entry.get("path") or ""
        parts = set(path.split("/"))
        if parts & SKIP_DIR_PARTS or path.endswith(SKIP_SUFFIXES):
            dropped += 1
            continue
        if language_of(path) is None:
            dropped += 1
            continue
        if (entry.get("size") or 0) > MAX_FILE_BYTES:
            dropped += 1
            continue
        picked.append(entry)
    if len(picked) > MAX_FILES:
        dropped += len(picked) - MAX_FILES
        picked = picked[:MAX_FILES]
    return picked, dropped


def _nearest_symbol(lines: list[str], upto: int) -> Optional[str]:
    """The last def/class/func-like declaration at or before line ``upto`` (for a heading)."""
    for i in range(min(upto, len(lines)) - 1, -1, -1):
        if _SYMBOL_RE.match(lines[i]):
            return lines[i].strip()[:200]
    return None


def chunk_file(path: str, content: str) -> list[dict]:
    """Split a source file into overlapping line-windows, each tagged with the nearest
    preceding symbol. Pure. Returns [{chunk_index, symbol, content}]."""
    if not content or not content.strip():
        return []
    lines = content.splitlines()
    out: list[dict] = []
    step = max(1, CHUNK_LINES - CHUNK_OVERLAP)
    idx = 0
    for start in range(0, len(lines), step):
        window = lines[start:start + CHUNK_LINES]
        body = "\n".join(window).strip()
        if not body:
            continue
        out.append({
            "chunk_index": idx,
            "symbol": _nearest_symbol(lines, start + 1),
            "content": body,
        })
        idx += 1
        if start + CHUNK_LINES >= len(lines):
            break
    return out


def _hash(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8", "replace")).hexdigest()


def _token_estimate(s: str) -> int:
    return max(1, len(s) // 4)


def index_repo(db, repository: Repository) -> dict:
    """(Re)index a repo's source into code_chunks. Skips files whose hash is unchanged.
    Fail-open: returns a summary dict; never raises."""
    if repository is None or not repository.workspace_id:
        return {"indexed_files": 0, "reason": "no workspace"}
    pair = github_install.workspace_token(db, repository.workspace_id)
    if not pair:
        return {"indexed_files": 0, "reason": "github not connected"}
    token = pair[0]
    owner = repository.github_owner
    name = repository.github_repo
    if not (owner and name):
        return {"indexed_files": 0, "reason": "repo not linked to a github repo"}

    tree = github_api.get_repo_tree(token, owner, name)
    selected, dropped = select_files(tree)
    if dropped:
        logger.info("code_index %s/%s: dropped %d files (vendored/oversize/non-source/cap)",
                    owner, name, dropped)

    model = settings.DEDUP_EMBEDDING_MODEL
    indexed_files = 0
    chunks_written = 0
    skipped = 0
    for entry in selected:
        path = entry["path"]
        content = github_api.get_file_content(token, owner, name, path)
        if content is None:
            continue
        fhash = _hash(content)
        existing = (db.query(CodeChunk)
                    .filter(CodeChunk.repository_id == repository.id, CodeChunk.path == path)
                    .first())
        if existing is not None and existing.file_hash == fhash:
            skipped += 1
            continue
        # Changed (or new) → replace this file's chunks.
        db.query(CodeChunk).filter(CodeChunk.repository_id == repository.id,
                                   CodeChunk.path == path).delete()
        lang = language_of(path)
        for ch in chunk_file(path, content):
            vec = _embed(ch["content"])
            db.add(CodeChunk(
                repository_id=repository.id, workspace_id=repository.workspace_id,
                path=path, chunk_index=ch["chunk_index"], symbol=ch["symbol"],
                language=lang, content=ch["content"], token_count=_token_estimate(ch["content"]),
                file_hash=fhash, embedding=vec,
                embedding_model=(model if vec is not None else None),
            ))
            chunks_written += 1
        indexed_files += 1
    db.flush()
    return {"indexed_files": indexed_files, "chunks": chunks_written,
            "skipped_unchanged": skipped, "dropped": dropped}


def run_index_repo(repository_id: str) -> dict:
    """Background entry point: own session, index, commit. Never raises."""
    db = SessionLocal()
    try:
        repo = db.query(Repository).filter(Repository.id == repository_id).first()
        if repo is None:
            return {"skipped": True, "reason": "repository not found"}
        summary = index_repo(db, repo)
        db.commit()
        return summary
    except Exception:
        db.rollback()
        logger.exception("code_index run failed for %s", repository_id)
        return {"error": True}
    finally:
        db.close()


def _rrf(rankings: list[list], k: int = 60) -> list:
    """Reciprocal Rank Fusion: merge ranked id-lists into one score-ordered id list."""
    score: dict = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return sorted(score, key=lambda c: score[c], reverse=True)


def search(db, *, query: str, repository_id=None, workspace_id=None, limit: int = 10) -> list[dict]:
    """Hybrid code search over the index, scoped to a repo OR a workspace. Combines
    Postgres FTS and (when an embed key is set) pgvector cosine via RRF. Never raises."""
    if not (query or "").strip() or not (repository_id or workspace_id):
        return []

    def _scope(q):
        if repository_id is not None:
            return q.filter(CodeChunk.repository_id == repository_id)
        return q.filter(CodeChunk.workspace_id == workspace_id)

    pool = max(limit * 4, 20)
    try:
        # FTS half.
        fts_q = _scope(
            db.query(CodeChunk.id)
            .filter(sa_text("to_tsvector('english', content) @@ websearch_to_tsquery('english', :q)"))
            .params(q=query)
            .order_by(sa_text("ts_rank(to_tsvector('english', content), websearch_to_tsquery('english', :q)) DESC"))
        )
        fts_ids = [r[0] for r in fts_q.limit(pool).all()]

        # Vector half (only if we can embed the query).
        vec_ids: list = []
        qvec = _embed(query)
        if qvec is not None:
            vec_q = _scope(
                db.query(CodeChunk.id)
                .filter(CodeChunk.embedding.isnot(None))
                .order_by(CodeChunk.embedding.cosine_distance(qvec))
            )
            vec_ids = [r[0] for r in vec_q.limit(pool).all()]

        merged = _rrf([fts_ids, vec_ids]) if vec_ids else fts_ids
        merged = merged[:limit]
        if not merged:
            return []
        rows = {c.id: c for c in db.query(CodeChunk).filter(CodeChunk.id.in_(merged)).all()}
        out = []
        for cid in merged:
            c = rows.get(cid)
            if c is None:
                continue
            out.append({
                "path": c.path, "symbol": c.symbol, "language": c.language,
                "chunk_index": c.chunk_index,
                "snippet": (c.content or "")[:800],
            })
        return out
    except Exception:
        logger.exception("code_index.search failed")
        return []
