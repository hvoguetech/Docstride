"""graph-svc dedup-merge alias normalization (atlas #637, slice 2 of #629).

Unit-tests the PURE remap logic (`_apply_aliases`) — no FalkorDB needed (it's imported lazily only inside
graph queries). This is what makes a human-confirmed merge survive every reconcile: on each extraction the
absorbed term id is rewritten to its canonical before the graph MERGE.

Run: `../api/.venv/bin/python -m pytest test_dedup_merge.py` from apps/graph-svc.
"""
from app.graph_store import _apply_aliases


NS = "ws_x"
_ALIAS = [{"from": f"{NS}:term:oms", "to": f"{NS}:term:order-management-system",
           "label": "Order Management System"}]


def test_absorbed_term_folds_into_canonical():
    terms = [{"id": f"{NS}:term:oms", "label": "OMS"},
             {"id": f"{NS}:term:order-management-system", "label": "Order Management System"},
             {"id": f"{NS}:term:api", "label": "API"}]
    mentions = [{"doc": "d1", "term_id": f"{NS}:term:oms"},
                {"doc": "d2", "term_id": f"{NS}:term:order-management-system"},
                {"doc": "d1", "term_id": f"{NS}:term:api"}]
    out_terms, out_mentions = _apply_aliases(terms, mentions, _ALIAS)

    ids = {t["id"] for t in out_terms}
    assert f"{NS}:term:oms" not in ids                       # absorbed term is gone
    assert f"{NS}:term:order-management-system" in ids       # canonical survives
    assert f"{NS}:term:api" in ids                           # unrelated term untouched
    # mentions repointed onto the canonical node
    assert {"doc": "d1", "term_id": f"{NS}:term:order-management-system"} in out_mentions
    assert all(m["term_id"] != f"{NS}:term:oms" for m in out_mentions)


def test_canonical_label_preferred_even_if_only_alias_extracted():
    # Only the acronym was extracted this round — it must still land as the canonical node + label.
    terms = [{"id": f"{NS}:term:oms", "label": "OMS"}]
    mentions = [{"doc": "d9", "term_id": f"{NS}:term:oms"}]
    out_terms, out_mentions = _apply_aliases(terms, mentions, _ALIAS)
    assert out_terms == [{"id": f"{NS}:term:order-management-system", "label": "Order Management System"}]
    assert out_mentions == [{"doc": "d9", "term_id": f"{NS}:term:order-management-system"}]


def test_no_aliases_is_passthrough():
    terms = [{"id": f"{NS}:term:api", "label": "API"}]
    mentions = [{"doc": "d1", "term_id": f"{NS}:term:api"}]
    assert _apply_aliases(terms, mentions, []) == (terms, mentions)
    assert _apply_aliases(terms, mentions, None) == (terms, mentions)


def test_dedups_when_both_forms_present():
    # Both "OMS" and its expansion extracted → collapse to a single canonical node.
    terms = [{"id": f"{NS}:term:oms", "label": "OMS"},
             {"id": f"{NS}:term:order-management-system", "label": "Order Management System"}]
    mentions = []
    out_terms, _ = _apply_aliases(terms, mentions, _ALIAS)
    assert len(out_terms) == 1
    assert out_terms[0]["id"] == f"{NS}:term:order-management-system"
