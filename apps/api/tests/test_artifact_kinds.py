"""Typed artifacts — pure validation tests for app/core/artifact_kinds.py (no database)."""

import pytest

from app.core import artifact_kinds as ak


def test_coerce_kind_defaults_and_normalizes():
    assert ak.coerce_kind(None) == "markdown"
    assert ak.coerce_kind("") == "markdown"
    assert ak.coerce_kind(" Mermaid ") == "mermaid"
    with pytest.raises(ak.ArtifactValidationError):
        ak.coerce_kind("spreadsheet")


def test_only_markdown_is_a_spec():
    assert ak.is_spec_kind("markdown") and ak.is_spec_kind(None)
    for k in ak.VISUAL_KINDS:
        assert not ak.is_spec_kind(k)


def test_markdown_passes_through_untouched():
    doc = {"type": "doc", "content": [{"type": "paragraph"}]}
    n = ak.normalize_revision("markdown", doc, "<p></p>", "body")
    assert n.content_json is doc and n.content_html == "<p></p>" and n.content_text == "body"


def test_mermaid_source_becomes_search_text():
    n = ak.normalize_revision("mermaid", {"source": "flowchart TD\n A-->B", "extra": 1})
    assert n.content_json == {"source": "flowchart TD\n A-->B"}
    assert n.content_text.startswith("flowchart") and n.content_html == ""


def test_datamodel_layout_is_cleaned_and_validated():
    n = ak.normalize_revision("datamodel", {"source": "model A { id Int @id }", "layout": {"A": {"x": "10", "y": 2}}})
    assert n.content_json["layout"] == {"A": {"x": 10.0, "y": 2.0}}
    with pytest.raises(ak.ArtifactValidationError):
        ak.normalize_revision("datamodel", {"source": "x", "layout": {"A": {"x": "left"}}})
    with pytest.raises(ak.ArtifactValidationError):
        ak.normalize_revision("datamodel", {"layout": {}})


def test_mockup_html_never_lands_in_content_html():
    markup = "<html><head><style>p{}</style><script>alert(1)</script></head><body><h1>Hi &amp; bye</h1></body></html>"
    n = ak.normalize_revision("mockup", {"html": markup}, content_html=markup)
    assert n.content_html == ""
    assert n.content_text == "Hi & bye"
    assert "alert" not in n.content_text


def test_excalidraw_text_labels_and_limits():
    els = [
        {"type": "rectangle", "id": "r"},
        {"type": "text", "id": "t", "text": "API Gateway"},
        {"type": "text", "id": "d", "text": "gone", "isDeleted": True},
    ]
    n = ak.normalize_revision("excalidraw", {"elements": els})
    assert n.content_text == "API Gateway"
    assert n.content_json["appState"] == {} and n.content_json["files"] == {}
    with pytest.raises(ak.ArtifactValidationError):
        ak.normalize_revision("excalidraw", {"elements": "nope"})
    too_many = [{"type": "rectangle"}] * (ak.MAX_EXCALIDRAW_ELEMENTS + 1)
    with pytest.raises(ak.ArtifactValidationError):
        ak.normalize_revision("excalidraw", {"elements": too_many})


def test_size_cap():
    big = "x" * (ak.MAX_ARTIFACT_BYTES + 10)
    with pytest.raises(ak.ArtifactValidationError, match="limit"):
        ak.normalize_revision("mermaid", {"source": big})


def test_json_string_is_accepted_and_non_object_rejected():
    assert ak.normalize_revision("mermaid", '{"source": "graph LR"}').content_text == "graph LR"
    with pytest.raises(ak.ArtifactValidationError):
        ak.normalize_revision("mermaid", ["not", "an", "object"])


def test_empty_content_is_valid_for_every_kind():
    for k in ak.ARTIFACT_KINDS:
        ak.normalize_revision(k, ak.empty_content(k))
