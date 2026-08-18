"""graph-svc conflict surfacing + confidence bands (atlas #639, part of #629).

Unit-tests the PURE parts — snippet extraction, multi-doc candidate selection, and band mapping. The LLM
adjudication is not exercised here (that's the network tier). Run:
`../api/.venv/bin/python -m pytest test_conflict.py` from apps/graph-svc.
"""
from app.conflict import _snippet, term_doc_snippets
from app.scoring import band


def test_snippet_windows_around_first_occurrence():
    text = "Intro. The Order is the customer's purchase request. More text after."
    sn = _snippet(text, "Order", width=20)
    assert "Order" in sn
    assert len(sn) <= 20 + len("Order") + 2       # window + label (+ strip slack)


def test_snippet_absent_label_is_empty():
    assert _snippet("nothing relevant here", "Order") == ""


def test_candidates_keep_only_multi_doc_terms():
    terms = [("ns:term:order", "Order", 3), ("ns:term:sku", "SKU", 1)]
    documents = [
        {"id": "d1", "text": "The Order represents a confirmed purchase."},
        {"id": "d2", "text": "An Order is any item in the cart, confirmed or not."},   # divergent def
        {"id": "d3", "text": "The SKU identifies a product variant."},                 # SKU: only 1 doc
    ]
    cand = term_doc_snippets(terms, documents)
    labels = {c["label"] for c in cand}
    assert "Order" in labels          # appears in d1 + d2 → candidate
    assert "SKU" not in labels        # only one doc mentions it → not a conflict candidate
    order = next(c for c in cand if c["label"] == "Order")
    assert {d["doc"] for d in order["defs"]} == {"d1", "d2"}


def test_candidates_ignore_short_labels():
    terms = [("ns:term:x", "X", 5)]
    documents = [{"id": "d1", "text": "X and X"}, {"id": "d2", "text": "X again"}]
    assert term_doc_snippets(terms, documents) == []


def test_band_tiers():
    assert band(0.95) == "high"
    assert band(0.85) == "high"
    assert band(0.7) == "needs-review"
    assert band(0.6) == "needs-review"
    assert band(0.4) == "low"
    assert band(None) == "low"
