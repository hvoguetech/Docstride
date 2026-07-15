"""Per-issue agent cost attribution (nhi.8 / Atlas Stream D).

Compute total_cost from model_prices x total_tokens (approximate: blended rate over
undifferentiated total_tokens), and roll cost up per issue across the runs that worked it.
The 'default' price row is seeded by sql/manual so unknown models still get a cost.

Real-Postgres savepoint harness (conftest.py).
"""

import uuid
from decimal import Decimal

from app.models.agent_trace import ModelPrice
from app.services import cost_service, run_lifecycle


def test_compute_cost_exact_model(db):
    m = f"test-model-{uuid.uuid4().hex[:6]}"
    db.add(ModelPrice(model=m, blended_per_1k=Decimal("0.05")))
    db.flush()
    assert cost_service.compute_total_cost(db, m, 2000) == Decimal("0.1000")  # 2000/1000 * 0.05


def test_compute_cost_zero_or_missing_tokens_is_none(db):
    m = f"test-model-{uuid.uuid4().hex[:6]}"
    db.add(ModelPrice(model=m, blended_per_1k=Decimal("0.05")))
    db.flush()
    assert cost_service.compute_total_cost(db, m, 0) is None
    assert cost_service.compute_total_cost(db, m, None) is None


def test_compute_cost_unknown_model_falls_back_to_default(db):
    # 'default' is seeded by the migration -> an unknown model still gets a non-None cost.
    cost = cost_service.compute_total_cost(db, f"no-such-model-{uuid.uuid4().hex[:6]}", 1000)
    assert cost is not None and cost > 0


def test_issue_cost_rollup(db, agent_user, make_issue):
    issue = make_issue()
    r1 = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="a1"
    )
    run_lifecycle.bind_bead(db, r1, issue=issue)
    r1.total_tokens = 1000
    r1.total_cost = Decimal("0.10")
    r2 = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="a2"
    )
    run_lifecycle.bind_bead(db, r2, issue=issue)
    r2.total_tokens = 500
    r2.total_cost = Decimal("0.05")
    db.flush()

    roll = cost_service.issue_cost(db, issue)
    assert roll["run_count"] == 2
    assert roll["total_tokens"] == 1500
    assert abs(roll["total_cost"] - 0.15) < 1e-9
    assert roll["currency"] == "USD" and roll["cost_is_approximate"] is True
    assert {b["agent_name"] for b in roll["by_run"]} == {"a1", "a2"}


def test_cost_from_split_uses_litellm_for_known_model(db):
    # No per-type model_prices row for this real model → LiteLLM's maintained map supplies
    # the exact per-type (incl. cache) cost, and cost_is_exact is True.
    split = {"input": 100000, "output": 50000, "cache_read": 20000, "cache_creation": 0}
    cost, exact = cost_service.compute_cost_from_split(db, "claude-opus-4-8", split)
    assert exact is True
    assert cost is not None and cost > 0
    assert cost == cost_service._litellm_cost("claude-opus-4-8", split)


def test_cost_from_split_falls_back_to_blended_for_unknown_model(db):
    # Unknown to both model_prices (no per-type row) and litellm → blended over the total via
    # the seeded 'default' row, cost_is_exact False.
    split = {"input": 500, "output": 500, "cache_read": 0, "cache_creation": 0}
    cost, exact = cost_service.compute_cost_from_split(db, "no-such-model-zzz", split)
    assert exact is False
    assert cost is not None and cost > 0  # 'default' blended row is seeded by the migration


def test_operator_per_type_override_wins_over_litellm(db):
    # An explicit per-type model_prices row for a model litellm ALSO knows must take precedence
    # over the litellm map. (litellm would price this ~$0.03; the override gives $3.00.)
    m = "claude-opus-4-8"
    db.query(ModelPrice).filter(ModelPrice.model == m).delete()  # unique model → replace any seeded row
    db.flush()
    db.add(ModelPrice(
        model=m, input_per_1k=Decimal("1"), output_per_1k=Decimal("2"),
        cache_read_per_1k=Decimal("0.1"), cache_write_per_1k=Decimal("0.5"),
    ))
    db.flush()
    # per-1k: 1000/1000*1 + 1000/1000*2 = 3.0
    cost, exact = cost_service.compute_cost_from_split(
        db, m, {"input": 1000, "output": 1000, "cache_read": 0, "cache_creation": 0})
    assert exact is True
    assert abs(float(cost) - 3.0) < 1e-9


def test_issue_cost_none_when_no_priced_runs(db, agent_user, make_issue):
    issue = make_issue()
    r = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="a"
    )
    run_lifecycle.bind_bead(db, r, issue=issue)
    r.total_tokens = 1000  # tokens but no total_cost computed
    db.flush()
    roll = cost_service.issue_cost(db, issue)
    assert roll["run_count"] == 1
    assert roll["total_tokens"] == 1000
    assert roll["total_cost"] is None  # no run had a resolvable cost
