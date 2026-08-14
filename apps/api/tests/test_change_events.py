"""SpecOps ChangeEvent impact-analysis parsing (atlas #608) — the fragile bits (JSON extraction +
normalization) unit-tested without a DB/LLM. End-to-end (create → analyze → impact) is verified live."""
from app.services import impact_analysis as ia


def test_extract_json_from_fenced_or_noisy():
    assert ia._extract_json('```json\n{"a":1}\n```') == '{"a":1}'
    assert ia._extract_json('Sure! {"affected":[]} done') == '{"affected":[]}'
    assert ia._extract_json('{"x":{"y":2}}') == '{"x":{"y":2}}'


def test_normalize_clamps_and_defaults():
    out = ia._normalize([
        {"target_type": "ac", "target_id": "abc", "target_ref": "AC-3", "severity": "HIGH", "rationale": "r"},
        {"target_type": "weird", "target_id": 7, "severity": "urgent"},   # bad type + bad severity
        "not a dict",
    ])
    assert len(out) == 2
    assert out[0] == {"target_type": "ac", "target_id": "abc", "target_ref": "AC-3", "severity": "high", "rationale": "r"}
    # bad target_type → 'ac'; non-string id → str; missing/invalid severity → 'medium'
    assert out[1]["target_type"] == "ac"
    assert out[1]["target_id"] == "7"
    assert out[1]["severity"] == "medium"


def test_normalize_non_list():
    assert ia._normalize(None) == []
    assert ia._normalize({"affected": 1}) == []
