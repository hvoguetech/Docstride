"""message_subtype classification — the directions a human gives an agent.

Every human ``message`` event is classified kickoff | steer | interrupt so the
mid-run directions ("steers") are cleanly retrievable, separate from the opening
ask and from ESC interrupts. Covered here:

* the pure classifier + transcript parser ordering (no DB),
* the live UserPromptSubmit ingest path (kickoff -> steer, interrupt marker),
* transcript backfill persisting the subtype,
* the GET /runs/{id}/events?message_subtype= retrieval filter.

Real-Postgres savepoint harness (conftest.py); needs schema at >= migration 0032.
"""

import json
import uuid

from app.services import transcript_parser as tp
from app.models.agent_trace import AgentTraceEvent, MESSAGE_SUBTYPES
from app.services import run_lifecycle


# ── pure classifier + parser ────────────────────────────────────────────────


def test_classify_user_message_kickoff_steer_interrupt():
    assert tp.classify_user_message("build it", is_first=True) == "kickoff"
    assert tp.classify_user_message("no, use Postgres", is_first=False) == "steer"
    assert tp.classify_user_message("[Request interrupted by user]", is_first=True) == "interrupt"
    assert (
        tp.classify_user_message("[Request interrupted by user for tool use]", is_first=False)
        == "interrupt"
    )
    # An interrupt never consumes the kickoff slot even when it comes first.
    assert tp.classify_user_message("  [Request interrupted by user]", is_first=True) == "interrupt"
    assert set(MESSAGE_SUBTYPES) == {"kickoff", "steer", "interrupt"}


def test_parse_transcript_classifies_in_order():
    convo = "\n".join(
        [
            json.dumps({"type": "user", "uuid": "1",
                        "message": {"role": "user", "content": "build the thing"}}),
            json.dumps({"type": "assistant", "uuid": "a1",
                        "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}}),
            json.dumps({"type": "user", "uuid": "2",
                        "message": {"role": "user", "content": "actually use Postgres"}}),
            json.dumps({"type": "user", "uuid": "3",
                        "message": {"role": "user",
                                    "content": "[Request interrupted by user for tool use]"}}),
            json.dumps({"type": "user", "uuid": "4",
                        "message": {"role": "user", "content": "add tests"}}),
        ]
    )
    evs = tp.parse_transcript(convo)
    user = [e for e in evs if e["type"] == "message" and e["role"] == "user"]
    assert [e["message_subtype"] for e in user] == ["kickoff", "steer", "interrupt", "steer"]
    # Non-user events are never tagged.
    assert all("message_subtype" not in e for e in evs if not (e["type"] == "message" and e["role"] == "user"))


# ── live UserPromptSubmit ingest ────────────────────────────────────────────


def _post_prompt(client, session_id, prompt):
    return client.post(
        "/api/v1/telemetry/event",
        json={"session_id": session_id, "hook_event_name": "UserPromptSubmit", "prompt": prompt},
    )


def _user_msgs(db, run_id):
    return (
        db.query(AgentTraceEvent)
        .filter(
            AgentTraceEvent.run_id == run_id,
            AgentTraceEvent.type == "message",
            AgentTraceEvent.role == "user",
        )
        .order_by(AgentTraceEvent.seq)
        .all()
    )


def test_live_ingest_first_prompt_is_kickoff_then_steer(client, db):
    sid = f"sub-{uuid.uuid4().hex[:8]}"
    r1 = _post_prompt(client, sid, "build the feature")
    assert r1.status_code == 200
    run_id = r1.json()["run_id"]
    _post_prompt(client, sid, "actually, add a migration too")

    rows = _user_msgs(db, run_id)
    assert [r.message_subtype for r in rows] == ["kickoff", "steer"]


def test_live_ingest_detects_interrupt_marker(client, db):
    sid = f"sub-{uuid.uuid4().hex[:8]}"
    run_id = _post_prompt(client, sid, "start the work").json()["run_id"]
    _post_prompt(client, sid, "[Request interrupted by user for tool use]")
    rows = _user_msgs(db, run_id)
    assert [r.message_subtype for r in rows] == ["kickoff", "interrupt"]


# ── transcript backfill persists the subtype ────────────────────────────────


def test_ingest_transcript_persists_message_subtype(client, db, agent_user):
    run = run_lifecycle.open_run(
        db, session_id=f"tx-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t",
    )
    db.flush()
    transcript = "\n".join(
        [
            json.dumps({"type": "user", "uuid": "1",
                        "message": {"role": "user", "content": "implement X"}}),
            json.dumps({"type": "user", "uuid": "2",
                        "message": {"role": "user", "content": "rename it to Y"}}),
        ]
    )
    resp = client.post(
        f"/api/v1/runs/{run.id}/ingest-transcript",
        json={"transcript_text": transcript},
    )
    assert resp.status_code == 200, resp.text
    rows = _user_msgs(db, run.id)
    assert [r.message_subtype for r in rows] == ["kickoff", "steer"]


# ── retrieval filter ────────────────────────────────────────────────────────


def test_events_endpoint_filters_by_message_subtype(client, db, agent_user):
    run = run_lifecycle.open_run(
        db, session_id=f"q-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t",
    )
    db.flush()
    rows = [
        AgentTraceEvent(run_id=run.id, seq=0, type="message", role="user",
                        message_subtype="kickoff", preview="build it"),
        AgentTraceEvent(run_id=run.id, seq=1, type="tool_use", role="tool", tool_name="Bash"),
        AgentTraceEvent(run_id=run.id, seq=2, type="message", role="user",
                        message_subtype="steer", preview="use Postgres"),
        AgentTraceEvent(run_id=run.id, seq=3, type="message", role="user",
                        message_subtype="steer", preview="add tests"),
    ]
    for r in rows:
        db.add(r)
    db.flush()

    # Runs are tenant-guarded (a repo-less run is readable only by its own agent), so read as the agent.
    client.set_user(agent_user)
    steers = client.get(f"/api/v1/runs/{run.id}/events", params={"message_subtype": "steer"})
    assert steers.status_code == 200
    body = steers.json()
    assert [e["preview"] for e in body["events"]] == ["use Postgres", "add tests"]
    assert all(e["message_subtype"] == "steer" for e in body["events"])

    # Unfiltered still returns everything, and exposes the subtype on each event.
    all_ev = client.get(f"/api/v1/runs/{run.id}/events").json()["events"]
    assert len(all_ev) == 4
    by_seq = {e["seq"]: e["message_subtype"] for e in all_ev}
    assert by_seq == {0: "kickoff", 1: None, 2: "steer", 3: "steer"}


# ── live + transcript: directions land exactly once (no double-listing) ──────


def test_transcript_backfill_supersedes_live_user_prompts(client, db):
    """With UserPromptSubmit live capture ON, the SessionEnd transcript backfill must
    replace the live user-prompt rows, not duplicate them."""
    sid = f"dup-{uuid.uuid4().hex[:8]}"
    run_id = _post_prompt(client, sid, "implement the parser").json()["run_id"]
    _post_prompt(client, sid, "actually, rename it to Y")
    # Two live directions captured.
    assert len(_user_msgs(db, run_id)) == 2

    transcript = "\n".join(
        [
            json.dumps({"type": "user", "uuid": "1",
                        "message": {"role": "user", "content": "implement the parser"}}),
            json.dumps({"type": "user", "uuid": "2",
                        "message": {"role": "user", "content": "actually, rename it to Y"}}),
        ]
    )
    resp = client.post(f"/api/v1/runs/{run_id}/ingest-transcript",
                       json={"transcript_text": transcript})
    assert resp.status_code == 200, resp.text

    rows = _user_msgs(db, run_id)
    # Exactly two — the transcript copies — not four. Live copies were superseded.
    assert len(rows) == 2
    assert [r.message_subtype for r in rows] == ["kickoff", "steer"]
    assert all(r.payload and r.payload.get("_source") == "transcript" for r in rows)
