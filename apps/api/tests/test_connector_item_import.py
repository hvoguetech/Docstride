"""Defensive parsing for connector-item import (atlas #580): whatever a connector returns, we get a
usable (title, content) — Jira-shaped, Linear-shaped, or an unfamiliar payload (JSON dumped, nothing lost)."""
from app.api.workspace_scoped import _connector_item_to_doc


def test_jira_shape():
    out = {"issue": {"key": "PROJ-123", "fields": {"summary": "Fix login", "description": "Steps..."}}}
    title, content = _connector_item_to_doc(out, key="PROJ-123", connector="jira")
    assert title == "Fix login"
    assert "PROJ-123" in content and "Steps..." in content


def test_linear_shape():
    out = {"identifier": "ENG-42", "title": "Rate limit", "description": "add limiter"}
    title, content = _connector_item_to_doc(out, key="ENG-42", connector="linear")
    assert title == "Rate limit" and "ENG-42" in content and "add limiter" in content


def test_unknown_shape_dumps_json():
    out = {"weird": {"nested": [1, 2, 3]}}
    title, content = _connector_item_to_doc(out, key="X-1")
    assert title  # falls back to key / 'Imported item'
    assert "weird" in content  # raw JSON preserved


def test_title_capped_and_fallback():
    title, _ = _connector_item_to_doc({"summary": "a" * 500}, key="K")
    assert len(title) <= 200
    t2, _ = _connector_item_to_doc("just a string", key="K-9")
    assert t2 == "K-9"
