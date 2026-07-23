"""Telemetry Analytics dashboard backend (atlas #262).

Covers the data-integrity rollups (apply_event_rollups populates the columns ingest used to
leave NULL) and the aggregation endpoints (time-series + pivot), against dev Postgres via the
savepoint harness in conftest.py. The client authenticates as ``owner`` (who owns ``repo``),
so runs attributed to ``repo`` are in the caller's accessible set.
"""
import uuid
from decimal import Decimal

from app.models.agent_trace import AgentRun, AgentTraceEvent, ModelPrice
from app.services import run_lifecycle


def _run(db, repo, *, model="m1", status="completed"):
    r = AgentRun(repository_id=repo.id, agent_name="tester", model=model, status=status)
    db.add(r)
    db.flush()
    return r


def _ev(db, run, seq, etype, **kw):
    row = AgentTraceEvent(run_id=run.id, seq=seq, type=etype, **kw)
    db.add(row)
    return row


def test_apply_event_rollups_populates_columns(db, repo):
    model = f"tm-{uuid.uuid4().hex[:6]}"
    db.add(ModelPrice(
        model=model, input_per_1k=Decimal("1"), output_per_1k=Decimal("2"),
        cache_read_per_1k=Decimal("0.1"), cache_write_per_1k=Decimal("0.5"),
        blended_per_1k=Decimal("1"),
    ))
    run = _run(db, repo, model=model)
    # assistant turn carries the per-type token split; two tool calls (one errored),
    # one subagent; two distinct turns.
    _ev(db, run, 0, "message", role="assistant", tokens=100,
        input_tokens=60, output_tokens=30, cache_read_tokens=10, cache_creation_tokens=0, turn_index=0)
    _ev(db, run, 1, "tool_use", role="tool", tool_name="Bash", turn_index=0)
    _ev(db, run, 2, "tool_result", role="tool", is_error=True, turn_index=0)
    _ev(db, run, 3, "tool_use", role="tool", tool_name="Edit", turn_index=1)
    _ev(db, run, 4, "subagent", role="assistant", turn_index=1)
    db.flush()

    run_lifecycle.apply_event_rollups(db, run)

    assert run.error_count == 1
    assert run.tool_call_count == 2
    assert run.subagent_count == 1
    assert (run.input_tokens, run.output_tokens, run.cache_read_tokens) == (60, 30, 10)
    assert run.total_tokens == 100          # recomputed from the split
    assert run.turn_count == 2              # max turn_index (1) + 1
    assert run.cost_is_exact is True        # per-type rates were all present
    # 60/1000*1 + 30/1000*2 + 10/1000*0.1 + 0 = 0.06 + 0.06 + 0.001 = 0.121
    assert abs(float(run.total_cost) - 0.121) < 1e-6


def test_rollups_fall_back_to_blended_without_split(db, repo):
    """A pre-split run (event tokens but no per-type split) keeps the summed total + a
    blended, non-exact cost."""
    run = _run(db, repo, model=f"tm-{uuid.uuid4().hex[:6]}")
    _ev(db, run, 0, "message", role="assistant", tokens=500, turn_index=0)  # no split columns
    _ev(db, run, 1, "tool_use", role="tool", tool_name="Bash", turn_index=0)
    db.flush()

    run_lifecycle.apply_event_rollups(db, run)

    assert run.tool_call_count == 1
    assert run.total_tokens == 500          # from summed event.tokens
    assert run.cost_is_exact is False
    assert (run.input_tokens, run.output_tokens) == (0, 0)


def test_timeseries_endpoint_buckets_in_ist(client, db, repo):
    _run(db, repo)
    _run(db, repo)
    db.flush()
    resp = client.get("/api/v1/runs/timeseries?metric=runs&interval=day&days=30")
    assert resp.status_code == 200
    body = resp.json()
    assert body["timezone"] == "Asia/Kolkata"
    assert body["interval"] == "day"
    assert sum(p["value"] for p in body["series"]) >= 2


def test_timeseries_rejects_bad_interval_and_metric(client):
    assert client.get("/api/v1/runs/timeseries?interval=year").status_code == 422
    assert client.get("/api/v1/runs/timeseries?metric=bogus").status_code == 422


def test_pivot_groups_by_model(client, db, repo):
    _run(db, repo, model="m1")
    _run(db, repo, model="m1")
    _run(db, repo, model="m2")
    db.flush()
    resp = client.get("/api/v1/runs/pivot?metric=runs&dimension=model&days=30")
    assert resp.status_code == 200
    rows = {r["key"]: r["value"] for r in resp.json()["rows"]}
    assert rows.get("m1") == 2
    assert rows.get("m2") == 1


def test_pivot_rejects_unknown_dimension(client):
    assert client.get("/api/v1/runs/pivot?dimension=bogus").status_code == 422


def test_backfill_rollups_populates_existing_runs(client, db, repo):
    run = _run(db, repo, model=f"tm-{uuid.uuid4().hex[:6]}")
    _ev(db, run, 0, "tool_use", role="tool", tool_name="Bash", turn_index=0)
    _ev(db, run, 1, "tool_result", role="tool", is_error=True, turn_index=0)
    db.flush()
    # Precondition: the rollups are unpopulated.
    assert run.error_count is None and run.tool_call_count is None

    resp = client.post("/api/v1/runs/backfill-rollups?limit=100")
    assert resp.status_code == 200
    assert resp.json()["processed"] >= 1

    db.refresh(run)
    assert run.error_count == 1
    assert run.tool_call_count == 1
