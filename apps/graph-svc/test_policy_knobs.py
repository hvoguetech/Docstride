"""graph-svc configurable detection knobs (atlas #638, part of #629).

Unit-tests the PURE policy surface — the confidence-band cut-offs and the dedup candidate recall toggles
(Jaccard threshold, acronym block, containment block) that Atlas passes down from a workspace/repo policy.
Run: `../api/.venv/bin/python -m pytest test_policy_knobs.py` from apps/graph-svc.
"""
from app.dedup import candidate_pairs
from app.scoring import band


def _has(pairs, a, b):
    return any({x, y} == {a, b} for x, y in pairs)


def test_band_respects_custom_cutoffs():
    assert band(0.9, floor=0.6, high=0.85) == "high"
    assert band(0.7, floor=0.6, high=0.85) == "needs-review"
    assert band(0.7, floor=0.6, high=0.65) == "high"            # a lower `high` promotes the same score
    assert band(0.5, floor=0.6) == "low"
    assert band(0.55, floor=0.5, high=0.85) == "needs-review"   # a lower floor surfaces it


def test_acronym_toggle():
    terms = [("t:oms", "OMS", 2), ("t:exp", "Order Management System", 3)]
    assert _has(candidate_pairs(terms), "t:oms", "t:exp")               # acronym block links them
    assert not _has(candidate_pairs(terms, acronym=False), "t:oms", "t:exp")


def test_containment_toggle():
    # contained + shared token 'order', but jaccard = 1/4 < 0.5 → ONLY containment links them
    terms = [("t:o", "Order", 2), ("t:omsw", "Order Management System Workflow", 3)]
    assert _has(candidate_pairs(terms), "t:o", "t:omsw")
    assert not _has(candidate_pairs(terms, containment=False), "t:o", "t:omsw")


def test_jaccard_threshold_controls_recall():
    # 'user account' vs 'user profile' share only 'user' → jaccard 1/3 ≈ 0.33
    terms = [("t:ua", "user account", 2), ("t:up", "user profile", 3)]
    assert not _has(candidate_pairs(terms), "t:ua", "t:up")             # 0.33 < 0.5 default → dropped
    assert _has(candidate_pairs(terms, jaccard=0.3), "t:ua", "t:up")    # relaxed recall → candidate


def test_identical_label_pairs_are_dropped():
    """Two distinct nodes with the SAME label (a duplicate-node artifact) never surface as a review
    candidate — 'MCP → MCP' carries no decision (atlas #683)."""
    terms = [("t:mcp1", "MCP", 2), ("t:mcp2", "MCP", 3),                  # identical → dropped
             ("t:hg1", "human-gated", 1), ("t:hg2", "human gated", 1)]    # punct-only diff → dropped
    assert not _has(candidate_pairs(terms), "t:mcp1", "t:mcp2")
    assert not _has(candidate_pairs(terms), "t:hg1", "t:hg2")


def test_singular_plural_pairs_still_kept():
    """A real singular/plural pair has DIFFERENT normalized labels → still a candidate (the guard must
    not over-filter)."""
    terms = [("t:ck", "Credit Card", 2), ("t:cks", "Credit Cards", 3)]
    assert _has(candidate_pairs(terms), "t:ck", "t:cks")
