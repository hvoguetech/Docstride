"""Architecture artifact structural validator (Phase 0, bead s25.1).

Pure/deterministic validator — no DB, no LLM. Covers reference integrity,
queue producer/consumer completeness, required fields, enum warnings, the
decision gate, and fail-open behavior.
"""

import copy

from app.services import architecture_structure as arch


# A well-formed artifact (docs §3 worked example).
VALID = {
    "components": [
        {"id": "api", "name": "FastAPI API", "responsibility": "handles doc saves", "stack": "Python/FastAPI"},
        {"id": "worker", "name": "Scoring worker", "responsibility": "consumes scoring jobs"},
    ],
    "connections": [
        {"from": "api", "to": "scoring_queue", "transport": "async_queue", "contract": "ScoringJob{doc_id}"},
        {"from": "worker", "to": "postgres", "transport": "sync_http"},
    ],
    "queues": [
        {"name": "scoring_queue", "producer": "api", "consumer": "worker", "delivery": "at_least_once", "dlq": True},
    ],
    "caches": [
        {"name": "quality_score", "store": "railway:Redis", "invalidate_on": "revision_created"},
    ],
    "datastores": [
        {"name": "postgres", "owner": "api", "holds": ["documents", "spec_quality_scores"]},
    ],
    "nfrs": [
        {"metric": "scoring_latency_p95", "target": "< 30s", "rationale": "advisory"},
    ],
    "adrs": [
        {"id": "ADR-1", "decision": "async via queue", "why": "slow LLM must not block save", "status": "accepted"},
    ],
    "open_questions": [
        {"q": "reuse worker or add new?", "options": ["reuse", "new"], "status": "resolved", "resolution": "reuse"},
    ],
}


def _valid():
    return copy.deepcopy(VALID)


def test_valid_artifact_passes_clean():
    r = arch.validate(_valid())
    assert r.ok, [i.as_dict() for i in r.errors]
    assert r.errors == []


def test_entity_counts():
    counts = arch.entity_counts(_valid())
    assert counts["components"] == 2 and counts["queues"] == 1 and counts["adrs"] == 1


# ── Reference integrity ──────────────────────────────────────────────────────

def test_connection_to_unknown_node_is_error():
    a = _valid()
    a["connections"].append({"from": "api", "to": "ghost", "transport": "sync_http"})
    r = arch.validate(a)
    assert not r.ok
    assert any(i.code == "unknown_reference" and i.ref == "ghost" for i in r.errors)


def test_datastore_owner_must_be_component():
    a = _valid()
    a["datastores"][0]["owner"] = "nobody"
    r = arch.validate(a)
    assert not r.ok
    assert any(i.code == "unknown_reference" and i.entity == "datastores" for i in r.errors)


def test_queue_producer_consumer_must_be_components():
    a = _valid()
    a["queues"][0]["consumer"] = "nope"
    r = arch.validate(a)
    assert not r.ok
    assert any(i.code == "unknown_reference" and i.entity == "queues" and i.ref == "nope" for i in r.errors)


def test_queue_missing_consumer_is_missing_field():
    a = _valid()
    del a["queues"][0]["consumer"]
    r = arch.validate(a)
    assert not r.ok
    assert any(i.code == "missing_field" and i.entity == "queues" for i in r.errors)


def test_duplicate_component_id_is_error():
    a = _valid()
    a["components"].append({"id": "api", "name": "dup", "responsibility": "x"})
    r = arch.validate(a)
    assert any(i.code == "duplicate_id" and i.ref == "api" for i in r.errors)


def test_duplicate_adr_id_is_error():
    a = _valid()
    a["adrs"].append({"id": "ADR-1", "decision": "d", "why": "w", "status": "accepted"})
    r = arch.validate(a)
    assert any(i.code == "duplicate_id" and i.entity == "adrs" for i in r.errors)


# ── Required fields ──────────────────────────────────────────────────────────

def test_component_missing_required_field():
    a = _valid()
    del a["components"][0]["responsibility"]
    r = arch.validate(a)
    assert not r.ok
    assert any(i.code == "missing_field" and i.entity == "components" for i in r.errors)


def test_empty_string_counts_as_missing():
    a = _valid()
    a["components"][0]["name"] = "   "
    r = arch.validate(a)
    assert any(i.code == "missing_field" for i in r.errors)


# ── Enum warnings (soft) ─────────────────────────────────────────────────────

def test_unknown_transport_is_warning_not_error():
    a = _valid()
    a["connections"][0]["transport"] = "carrier_pigeon"
    r = arch.validate(a)
    assert r.ok  # still well-formed
    assert any(i.code == "unknown_enum" and i.entity == "connections" for i in r.warnings)


def test_unknown_delivery_is_warning():
    a = _valid()
    a["queues"][0]["delivery"] = "maybe_once"
    r = arch.validate(a)
    assert r.ok
    assert any(i.code == "unknown_enum" and i.entity == "queues" for i in r.warnings)


# ── Bad shapes ───────────────────────────────────────────────────────────────

def test_non_object_root():
    r = arch.validate("nope")
    assert not r.ok
    assert any(i.code == "not_an_object" for i in r.errors)


def test_entity_not_a_list():
    a = _valid()
    a["components"] = {"id": "x"}
    r = arch.validate(a)
    assert any(i.code == "not_a_list" and i.entity == "components" for i in r.errors)


def test_item_not_an_object():
    a = _valid()
    a["nfrs"] = ["just a string"]
    r = arch.validate(a)
    assert any(i.code == "not_an_object" and i.entity == "nfrs" for i in r.errors)


def test_empty_artifact_is_valid():
    r = arch.validate(dict(arch.EMPTY_ARTIFACT))
    assert r.ok


def test_missing_entities_are_fine():
    r = arch.validate({"components": [{"id": "a", "name": "A", "responsibility": "r"}]})
    assert r.ok


# ── Decision gate (Phase 1 helper) ───────────────────────────────────────────

def test_gate_clean_when_resolved_and_accepted():
    assert arch.gate_blockers(_valid()) == []


def test_gate_blocks_on_open_question():
    a = _valid()
    a["open_questions"][0]["status"] = "open"
    reasons = arch.gate_blockers(a)
    assert any("open question" in r for r in reasons)


def test_gate_blocks_on_proposed_adr():
    a = _valid()
    a["adrs"][0]["status"] = "proposed"
    reasons = arch.gate_blockers(a)
    assert any("ADR" in r for r in reasons)


def test_validate_never_raises_on_garbage():
    for garbage in [None, 42, [], {"components": None}, {"queues": [None, 5]}]:
        arch.validate(garbage)  # must not raise
