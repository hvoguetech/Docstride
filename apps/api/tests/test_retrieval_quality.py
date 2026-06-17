"""Retrieval-quality tests (bead r75).

Two fixes are covered:
  * ``_relevance`` matches whole word tokens, not substrings, so "cat" no longer
    matches "category" — these cases need no database.
  * the candidate cap (``MAX_CANDIDATE_CHUNKS``) is now relevance-biased and
    deterministic, and ``assemble`` reports when it truncated the candidate set —
    these cases run against real chunks.
"""

import pytest

from app.services import context_assembly
from app.services.context_assembly import _relevance
from app.models.document import DocumentChunk
from app.models.issue import Issue  # noqa: F401  (ensures mappers configure)


# ── _relevance: word-token matching, no substring false positives (DB-free) ──


def test_no_query_is_neutral():
    assert _relevance("anything at all", None, None, []) == 1.0


def test_substring_no_longer_matches_across_word_boundary():
    # The prior substring impl scored this > 0 ("cat" in "category"); now it's 0.
    assert _relevance("category management plan", None, None, ["cat"]) == 0.0


def test_exact_token_full_coverage():
    assert _relevance("the cat sat down", None, None, ["cat"]) == 1.0


def test_partial_coverage_between_zero_and_one():
    # Two query terms, one present -> ~0.5 coverage plus a small tf bonus.
    r = _relevance("alpha alpha context", None, None, ["alpha", "beta"])
    assert 0.5 <= r < 0.65


def test_no_match_is_zero():
    assert _relevance("totally unrelated body", None, None, ["zebra"]) == 0.0


def test_term_frequency_ranks_within_same_coverage():
    once = _relevance("alpha mentioned once here", None, None, ["alpha", "beta"])
    many = _relevance("alpha alpha alpha alpha", None, None, ["alpha", "beta"])
    # Identical 0.5 distinct-term coverage; the denser chunk ranks higher.
    assert many > once


def test_title_match_adds_boost():
    body_only = _relevance("alpha body text", None, None, ["alpha", "beta"])
    with_title = _relevance("alpha body text", None, "beta release notes", ["alpha", "beta"])
    assert with_title > body_only


# ── assemble: candidate cap is reported and relevance-biased (DB-backed) ──────


def _chunk(db, doc, idx, content, heading=None, tokens=12):
    c = DocumentChunk(
        document_id=doc.id, chunk_index=idx, heading=heading,
        content=content, token_count=tokens,
    )
    db.add(c)
    db.flush()
    return c


def test_candidates_reported_and_not_truncated_under_cap(db, repo, make_spec_doc):
    doc = make_spec_doc()
    for i in range(3):
        _chunk(db, doc, i, f"chunk {i} mentions alpha")
    res = context_assembly.assemble(db, repository_id=repo.id, query="alpha", budget_tokens=10000)
    assert res["candidates_total"] == 3
    assert res["candidates_truncated"] is False


def test_matching_chunk_survives_the_cap_despite_db_order(db, repo, make_spec_doc, monkeypatch):
    """With an arbitrary-order cap the last-created matching chunk would be dropped;
    the term-bearing prefilter keeps it in the candidate set so it is still retrieved."""
    monkeypatch.setattr(context_assembly, "MAX_CANDIDATE_CHUNKS", 2)
    doc = make_spec_doc()
    for i in range(4):
        _chunk(db, doc, i, "unrelated filler text only")
    _chunk(db, doc, 99, "the special zebra marker phrase")  # created last, high index

    res = context_assembly.assemble(db, repository_id=repo.id, query="zebra", budget_tokens=10000)

    # Only the zebra chunk is eligible, so nothing was truncated...
    assert res["candidates_total"] == 5
    assert res["candidates_truncated"] is False
    # ...and it was retrieved despite the cap and its late creation order.
    contents = " ".join(it["content"] for it in res["items"])
    assert "zebra" in contents


def test_cap_truncation_is_reported(db, repo, make_spec_doc, monkeypatch):
    """When more eligible (term-bearing) chunks exist than the cap allows, the result
    says so instead of silently scoring an arbitrary subset."""
    monkeypatch.setattr(context_assembly, "MAX_CANDIDATE_CHUNKS", 2)
    doc = make_spec_doc()
    for i in range(3):
        _chunk(db, doc, i, f"alpha appears in chunk {i}")

    res = context_assembly.assemble(db, repository_id=repo.id, query="alpha", budget_tokens=10000)

    assert res["candidates_total"] == 3
    assert res["candidates_truncated"] is True
    assert len(res["items"]) == 2
