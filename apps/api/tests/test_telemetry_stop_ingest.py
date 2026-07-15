"""Stop-time transcript ingestion — capture fix.

Root cause of empty Model/Tokens/Turns/Cost across prod runs: transcript ingestion only
fired on SessionEnd, which almost never happens (abandoned sessions go stale), while Stop —
which fires after every response and uploads the transcript body — discarded it. This verifies
Stop now ingests the transcript (rollups + model populate) without closing the run.
"""
import json

from app.models.agent_trace import AgentRun

_TRANSCRIPT = "\n".join([
    json.dumps({
        "type": "assistant",
        "message": {
            "role": "assistant", "id": "m1", "model": "claude-opus-4-8",
            "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 20},
            "content": [
                {"type": "text", "text": "on it"},
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
            ],
        },
    }),
    json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"},
        ]},
    }),
])


def test_stop_ingests_transcript_populates_rollups_and_model(client, db):
    session_id = "sess-stop-ingest-1"

    # SessionStart opens the run (no model supplied by the hook).
    start = client.post("/api/v1/telemetry/event",
                        json={"session_id": session_id, "hook_event_name": "SessionStart"})
    assert start.status_code == 200
    run_id = start.json()["run_id"]

    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    assert run.model in (None, "")          # nothing captured yet
    assert run.total_tokens == 0

    # Stop uploads the transcript body — this must now ingest it.
    stop = client.post("/api/v1/telemetry/event", json={
        "session_id": session_id, "hook_event_name": "Stop",
        "transcript_text": _TRANSCRIPT,
    })
    assert stop.status_code == 200
    assert stop.json()["ingested"] is True

    db.expire_all()
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    assert run.status == "running"          # Stop does NOT close the run
    assert run.total_tokens == 170          # 100 + 50 + 20 from the usage split
    assert run.turn_count == 1              # one assistant turn
    assert run.tool_call_count == 1         # the Bash tool_use
    assert run.model == "claude-opus-4-8"   # backfilled from the transcript
    assert run.input_tokens == 100 and run.cache_read_tokens == 20
