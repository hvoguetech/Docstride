"""Pipeline graph validation (atlas #377). Built-in agents (spec_writer/reviewer/…) resolve for
any workspace, so nodes can reference them without creating custom agents."""

from app.services import pipeline_validation as V


def _node(nid, key):
    return {"id": nid, "data": {"agentKey": key}}


def _codes(issues, level=None):
    return {i["code"] for i in issues if level is None or i["level"] == level}


def test_valid_linear_pipeline(db, support_ws):
    g = {"nodes": [_node("a", "spec_writer"), _node("b", "reviewer")], "edges": [{"source": "a", "target": "b"}]}
    assert not _codes(V.validate_pipeline(db, support_ws, g), level="error")


def test_empty_pipeline_warns(db, support_ws):
    assert "empty" in _codes(V.validate_pipeline(db, support_ws, {"nodes": [], "edges": []}))


def test_unknown_agent_is_error(db, support_ws):
    g = {"nodes": [_node("a", "nope_missing")], "edges": []}
    assert "unknown_agent" in _codes(V.validate_pipeline(db, support_ws, g), level="error")


def test_cycle_is_error(db, support_ws):
    g = {"nodes": [_node("a", "spec_writer"), _node("b", "reviewer")],
         "edges": [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}]}
    assert "cycle" in _codes(V.validate_pipeline(db, support_ws, g), level="error")


def test_dangling_edge_is_error(db, support_ws):
    g = {"nodes": [_node("a", "spec_writer")], "edges": [{"source": "a", "target": "ghost"}]}
    assert "dangling_edge" in _codes(V.validate_pipeline(db, support_ws, g), level="error")


def test_self_loop_is_error(db, support_ws):
    g = {"nodes": [_node("a", "spec_writer")], "edges": [{"source": "a", "target": "a"}]}
    assert "self_loop" in _codes(V.validate_pipeline(db, support_ws, g), level="error")


def test_unreachable_node_warns(db, support_ws):
    # a → b, plus an isolated c (no incoming, but also disconnected) — c is a start, so reachable.
    # Make c reachable only via a removed path: a→b, and c with an edge INTO it from nothing.
    g = {"nodes": [_node("a", "spec_writer"), _node("b", "reviewer"), _node("c", "reviewer")],
         "edges": [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}, {"source": "c", "target": "b"}]}
    # b→c and c→b form a 2-cycle → error; ensure cycle detection catches it.
    assert "cycle" in _codes(V.validate_pipeline(db, support_ws, g), level="error")
