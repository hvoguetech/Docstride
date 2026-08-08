"""Budgeted, ranked context assembly (context supply chain, Phase 1).

The retrieval contract: given a task (query) and a token budget, return the most
relevant, current, authoritative slice of context that fits — in priority order, with
citations, and an honest account of what was dropped.

  score      = relevance x freshness x authority
  packing    = greedy by value-per-token (score / tokens), whole chunks first
  overflow   = drop low-value/atomic units; truncate one high-value splittable unit
               into any leftover space

Relevance is term-overlap for now (deterministic, testable); Phase 3 swaps in embeddings.
"""

import re
from collections import Counter
from datetime import datetime, timezone
from typing import List, Dict, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models.document import Document, DocumentChunk, ContextStatus
from . import context_taxonomy, chunking
from .token_counter import count_tokens, truncate_to_tokens, is_exact

MIN_USEFUL_TRUNCATION = 80  # don't truncate a chunk into a slot smaller than this (tokens)
MAX_CANDIDATE_CHUNKS = 2000  # safety cap on the lexical candidate set
# Hybrid retrieval (atlas #263 Phase 3): pull the N nearest chunks by pgvector cosine and blend
# their similarity into relevance, so a semantically-relevant chunk surfaces even with no literal
# term overlap. Fail-open to pure lexical when there's no embed key / no embedded chunks.
VECTOR_TOPK = 50            # nearest chunks to pull by cosine
VECTOR_SIM_FLOOR = 0.30     # ignore vector candidates below this cosine similarity (noise)
VECTOR_WEIGHT = 1.0         # weight on cosine similarity when blended (via max) with lexical relevance


def _tokenize_query(q: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (q or "").lower()) if len(t) > 2]


def _relevance(content: str, heading: Optional[str], title: Optional[str], q_terms: List[str]) -> float:
    """Distinct-query-term coverage with a term-frequency bonus and a title-match boost.
    Returns 1.0 when there is no query (neutral — freshness/authority then order).

    Matching is on whole word tokens, not substrings, so "cat" no longer matches
    "category". This trades a little stem recall (e.g. "auth" won't hit "authentication")
    for precision; semantic matching arrives with embeddings in Phase 3."""
    if not q_terms:
        return 1.0
    terms = set(q_terms)
    counts = Counter(re.findall(r"[a-z0-9]+", f"{heading or ''} {content or ''}".lower()))
    matched = [t for t in terms if counts.get(t)]
    if not matched:
        return 0.0
    coverage = len(matched) / len(terms)
    # Saturating term-frequency bonus (0..0.1): a chunk that repeats the matched
    # terms is more on-topic than one with a single passing mention. Kept small so
    # distinct-term coverage stays the dominant signal.
    avg_hits = sum(counts[t] for t in matched) / len(matched)
    base = min(1.0, coverage + 0.1 * (1.0 - 1.0 / (1.0 + avg_hits)))
    # Title-match boost (token-level).
    title_tokens = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
    if terms & title_tokens:
        base = min(1.0, base + 0.15)
    return base


def _freshness(doc: Document, now: datetime) -> float:
    ts = doc.updated_at or doc.created_at
    if ts is None:
        return 0.6
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    age_days = (now - ts).total_seconds() / 86400.0
    if age_days < 7:
        return 1.0
    if age_days < 30:
        return 0.8
    if age_days < 90:
        return 0.6
    if age_days < 365:
        return 0.4
    return 0.25


def _authority(doc: Document) -> float:
    """human-verified > human-authored > agent-authored (conflict-resolution order)."""
    if doc.verified_by_human:
        return 1.0
    if (doc.authored_by_type or "human") == "agent":
        return 0.6
    return 0.8


def _empty(budget: int) -> Dict:
    return {
        "items": [], "tokens_used": 0, "budget_tokens": budget,
        "dropped": 0, "truncated": False, "token_count_exact": is_exact(),
    }


def _item(s: Dict, content: str, tokens: int, truncated: bool = False) -> Dict:
    doc = s["doc"]
    c = s["chunk"]
    return {
        "source_document_id": str(doc.id),
        "document_title": doc.title,
        "context_type": doc.context_type.value if hasattr(doc.context_type, "value") else str(doc.context_type),
        "scope": "workspace" if doc.workspace_id else "repo",
        "heading": c.heading,
        "content": content,
        "tokens": tokens,
        "score": round(s["score"], 4),
        "relevance": round(s["relevance"], 4),
        "freshness": round(s["freshness"], 4),
        "authority": round(s["authority"], 4),
        "verified_by_human": bool(doc.verified_by_human),
        "truncated": truncated,
    }


def assemble(
    db: Session,
    repository_id,
    workspace_id=None,
    query: str = "",
    budget_tokens: int = 6000,
    types: Optional[List[str]] = None,
    pinned: Optional[List[Dict]] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Assemble a budgeted, ranked context window for a repository.

    Candidates are the repo's own documents PLUS any workspace-scoped knowledge
    (documents tagged with this repo's workspace_id) — so org/workspace-wide conventions
    are reachable from any repo, while repo-local docs stay private to their repo.

    pinned: list of {title, content} always included first (e.g. the task itself),
    even under budget pressure."""
    now = now or datetime.now(timezone.utc)

    if types:
        req_types = {context_taxonomy.coerce_type(t) for t in types}
    else:
        req_types = set(context_taxonomy.DEFAULT_RETRIEVAL_TYPES)

    # Scope: repo-local docs, plus workspace-global docs (opted in via workspace_id).
    scope_filter = Document.repository_id == repository_id
    if workspace_id is not None:
        scope_filter = or_(scope_filter, Document.workspace_id == workspace_id)

    # Candidate documents: in scope, active, not expired, requested types.
    docs = db.query(Document).filter(
        scope_filter,
        Document.context_status == ContextStatus.active,
        Document.context_type.in_(list(req_types)),
        or_(Document.expires_at.is_(None), Document.expires_at > now),
    ).all()

    items: List[Dict] = []
    used = 0

    # Reserved/pinned content is required — included first and counted against budget.
    for p in (pinned or []):
        ptokens = count_tokens(p.get("content") or "")
        items.append({
            "source_document_id": None,
            "document_title": p.get("title"),
            "context_type": "pinned",
            "scope": "pinned",
            "heading": None,
            "content": p.get("content") or "",
            "tokens": ptokens,
            "score": None, "relevance": None, "freshness": None, "authority": None,
            "verified_by_human": False, "truncated": False,
        })
        used += ptokens

    if not docs:
        return {
            "items": items, "tokens_used": used, "budget_tokens": budget_tokens,
            "dropped": 0, "truncated": False, "token_count_exact": is_exact(),
            "candidates_total": 0, "candidates_truncated": False,
        }

    doc_by_id = {d.id: d for d in docs}
    doc_ids = list(doc_by_id.keys())

    # Lazy backfill: docs created before Phase 1 (e.g. seed data) have no chunks yet.
    have_chunks = {
        r[0] for r in db.query(DocumentChunk.document_id)
        .filter(DocumentChunk.document_id.in_(doc_ids)).distinct().all()
    }
    backfilled = False
    for d in docs:
        if d.id not in have_chunks:
            chunking.reindex_document(db, d)
            backfilled = True
    if backfilled:
        db.commit()

    # Self-healing embeddings (atlas #263): chunks are rebuilt synchronously on every write, but
    # embedded off-request (best-effort async) — so a just-edited doc's fresh chunks can be
    # NULL-embedded and thus invisible to semantic search, letting stale/other docs dominate the
    # ranking ("changes didn't get reflected in the index"). Backfill missing embeddings for the
    # candidate set here (bounded, batched, fail-open) so retrieval reflects current content
    # regardless of whether the write-path async embed actually ran.
    if query and query.strip():
        try:
            if chunking.embed_missing_chunks(db, doc_ids):
                db.commit()
        except Exception:  # pragma: no cover - embedding is best-effort; never break retrieval
            db.rollback()

    q_terms = _tokenize_query(query)

    # Hybrid retrieval (atlas #263 Phase 3): embed the query and pull the nearest embedded chunks by
    # pgvector cosine, so semantically-relevant chunks surface even without literal term overlap.
    # Fail-open: no embed key / no embedded chunks → pure lexical (below), unchanged.
    vec_sim: Dict = {}
    vec_chunks: List = []
    if query and query.strip():
        qvec = None
        try:
            from . import llm_router
            qvec = llm_router.embed(query)
        except Exception:
            qvec = None
        if qvec is not None:
            try:
                dist = DocumentChunk.embedding.cosine_distance(qvec)
                for ch, d in (db.query(DocumentChunk, dist)
                              .filter(DocumentChunk.document_id.in_(doc_ids),
                                      DocumentChunk.embedding.isnot(None))
                              .order_by(dist).limit(VECTOR_TOPK).all()):
                    sim = 1.0 - float(d)
                    if sim >= VECTOR_SIM_FLOOR:
                        vec_sim[ch.id] = sim
                        vec_chunks.append(ch)
            except Exception:  # pragma: no cover - vector path is best-effort
                vec_sim, vec_chunks = {}, []

    # Candidate selection. The cap is a safety valve before Phase-3 embeddings, but it
    # must not silently drop the chunks that matter. When a query is present, restrict
    # candidates to term-bearing chunks with a recall-oriented substring prefilter
    # (precise scoring still happens in _relevance) — non-matching chunks score 0 and
    # are discarded anyway, so the cap should only ever apply to chunks that count.
    # Order deterministically so selection under the cap is reproducible, not arbitrary
    # DB order, and report when the cap actually truncated the eligible set.
    chunk_q = db.query(DocumentChunk).filter(DocumentChunk.document_id.in_(doc_ids))
    candidates_total = chunk_q.count()
    if q_terms:
        like_clauses = []
        for t in q_terms:
            pat = f"%{t}%"
            like_clauses.append(DocumentChunk.content.ilike(pat))
            like_clauses.append(DocumentChunk.heading.ilike(pat))
        chunk_q = chunk_q.filter(or_(*like_clauses))
    eligible_total = chunk_q.count()
    chunks = (
        chunk_q.order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
        .limit(MAX_CANDIDATE_CHUNKS)
        .all()
    )
    candidates_truncated = eligible_total > MAX_CANDIDATE_CHUNKS

    # Union in the vector-nearest chunks the lexical prefilter would miss (dedup by id).
    if vec_chunks:
        seen_ids = {c.id for c in chunks}
        chunks = list(chunks) + [c for c in vec_chunks if c.id not in seen_ids]

    scored: List[Dict] = []
    for c in chunks:
        doc = doc_by_id.get(c.document_id)
        if not doc:
            continue
        r = _relevance(c.content, c.heading, doc.title, q_terms)
        sim = vec_sim.get(c.id)
        if sim is not None:
            # Blend semantic similarity: a strong cosine match can carry a chunk that has no literal
            # term overlap (r_lex == 0), while lexical matches keep their score.
            r = max(r, VECTOR_WEIGHT * sim)
        if q_terms and r == 0.0:
            continue  # no lexical AND no (above-floor) semantic signal → skip
        f = _freshness(doc, now)
        a = _authority(doc)
        score = r * f * a
        tokens = c.token_count or count_tokens(c.content)
        scored.append({
            "chunk": c, "doc": doc, "score": score,
            "relevance": r, "freshness": f, "authority": a,
            "tokens": tokens, "density": (score / tokens) if tokens else 0.0,
        })

    # Highest value-per-token first; tie-break on absolute score.
    scored.sort(key=lambda x: (x["density"], x["score"]), reverse=True)

    # Pack whole chunks greedily; collect what doesn't fit.
    overflow: List[Dict] = []
    for s in scored:
        if used >= budget_tokens:
            overflow.append(s)
            continue
        if s["tokens"] <= budget_tokens - used:
            items.append(_item(s, s["chunk"].content, s["tokens"]))
            used += s["tokens"]
        else:
            overflow.append(s)

    # Top-off: truncate the single highest-value non-atomic overflow chunk into leftover.
    truncated = False
    leftover = budget_tokens - used
    if leftover >= MIN_USEFUL_TRUNCATION:
        for idx, s in enumerate(overflow):
            ctype = context_taxonomy.coerce_type(
                s["doc"].context_type.value if hasattr(s["doc"].context_type, "value") else s["doc"].context_type
            )
            if context_taxonomy.is_append_only(ctype):
                continue  # atomic units (decisions) are all-or-nothing — never truncate
            marker = " …[truncated]"
            prefix = truncate_to_tokens(s["chunk"].content, leftover - count_tokens(marker))
            content = prefix + marker
            items.append(_item(s, content, count_tokens(content), truncated=True))
            used += count_tokens(content)
            truncated = True
            overflow.pop(idx)
            break

    return {
        "items": items,
        "tokens_used": used,
        "budget_tokens": budget_tokens,
        "dropped": len(overflow),
        "truncated": truncated,
        "token_count_exact": is_exact(),
        "candidates_total": candidates_total,
        "candidates_truncated": candidates_truncated,
    }
