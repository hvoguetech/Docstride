"""Coding agent — autonomous tool loop (anthropic _chat seam mocked).

No DB and no network: the ``_chat`` seam is monkeypatched to script the model, and
tools run against a real temp dir, so the whole loop is exercised offline.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.agent import AgentConfig, CodingAgent, ToolBox, run_agent, tool_schemas
from app.agent import agent as agent_mod


# ── helpers ──────────────────────────────────────────────────────────────────
def _resp(text="", tool_uses=None, stop_reason=None):
    """Build a normalized _chat reply."""
    return {
        "text": text,
        "tool_uses": tool_uses or [],
        "stop_reason": stop_reason or ("tool_use" if tool_uses else "end_turn"),
    }


def _use(id, name, **inp):
    return {"id": id, "name": name, "input": inp}


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(settings, "CODING_AGENT_ENABLED", True)


def _script(monkeypatch, replies):
    """Feed `replies` to the loop in order; capture the messages each turn saw."""
    seen = []

    def fake_chat(messages, *, system, tools, model, max_tokens, api_key):
        seen.append({"messages": [dict(m) for m in messages], "tools": tools})
        return replies.pop(0)

    monkeypatch.setattr(agent_mod, "_chat", fake_chat)
    return seen


# ── enablement gate ───────────────────────────────────────────────────────────
def test_disabled_without_key(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    assert agent_mod.is_enabled() is False
    with pytest.raises(RuntimeError):
        run_agent("do a thing", workdir=str(tmp_path))


def test_enabled_with_key(enabled):
    assert agent_mod.is_enabled() is True


# ── the loop ───────────────────────────────────────────────────────────────────
def test_reads_file_then_answers(enabled, monkeypatch, tmp_path):
    (tmp_path / "hello.txt").write_text("the answer is 42\n")
    seen = _script(monkeypatch, [
        _resp(tool_uses=[_use("t1", "read_file", path="hello.txt")]),
        _resp(text="The file says the answer is 42.", stop_reason="end_turn"),
    ])

    result = run_agent("what does hello.txt say?", workdir=str(tmp_path))

    assert result.stop_reason == "end_turn"
    assert result.steps == 2
    assert "42" in result.text
    # the read_file output was fed back to the model as a tool_result
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "read_file"
    assert "the answer is 42" in result.tool_calls[0].output
    # second turn's transcript carries the assistant tool_use + the user tool_result
    second_turn_msgs = seen[1]["messages"]
    assert second_turn_msgs[-2]["role"] == "assistant"
    assert second_turn_msgs[-1]["role"] == "user"
    assert second_turn_msgs[-1]["content"][0]["type"] == "tool_result"


def test_writes_and_edits_file(enabled, monkeypatch, tmp_path):
    _script(monkeypatch, [
        _resp(tool_uses=[_use("w", "write_file", path="a/b.py", content="x = 1\n")]),
        _resp(tool_uses=[_use("e", "edit_file", path="a/b.py",
                              old_string="x = 1", new_string="x = 2")]),
        _resp(text="done", stop_reason="end_turn"),
    ])

    result = run_agent("create and tweak a file", workdir=str(tmp_path))

    assert (tmp_path / "a" / "b.py").read_text() == "x = 2\n"
    assert [c.name for c in result.tool_calls] == ["write_file", "edit_file"]
    assert not any(c.is_error for c in result.tool_calls)


def test_max_steps_forces_summary(enabled, monkeypatch, tmp_path):
    # Model never stops on its own: return a tool_use whenever tools are offered,
    # and a final summary only on the forced no-tools wrap-up call.
    def never_stops(messages, *, system, tools, model, max_tokens, api_key):
        if not tools:  # the forced final call passes tools=[]
            return _resp(text="ran out of steps, here is what I did", stop_reason="end_turn")
        return _resp(tool_uses=[_use("l", "list_dir", path=".")])

    monkeypatch.setattr(agent_mod, "_chat", never_stops)

    result = CodingAgent(AgentConfig(workdir=str(tmp_path), max_steps=3)).run("loop forever")

    assert result.stop_reason == "max_steps"
    assert result.steps == 3
    assert "ran out of steps" in result.text


def test_tool_error_is_recoverable(enabled, monkeypatch, tmp_path):
    seen = _script(monkeypatch, [
        _resp(tool_uses=[_use("r", "read_file", path="missing.txt")]),
        _resp(text="that file does not exist", stop_reason="end_turn"),
    ])

    result = run_agent("read a missing file", workdir=str(tmp_path))

    assert result.tool_calls[0].is_error is True
    # the error was surfaced to the model as an is_error tool_result (loop kept going)
    err_block = seen[1]["messages"][-1]["content"][0]
    assert err_block.get("is_error") is True
    assert result.text == "that file does not exist"


# ── sandbox / tool layer ────────────────────────────────────────────────────────
def test_path_escape_is_blocked(tmp_path):
    box = ToolBox(str(tmp_path))
    res = box.execute("read_file", {"path": "../../etc/passwd"})
    assert res.is_error is True
    assert "escapes" in res.output


def test_read_only_box_rejects_writes(tmp_path):
    box = ToolBox(str(tmp_path), allow_write=False, allow_bash=False)
    assert box.execute("write_file", {"path": "x", "content": "y"}).is_error is True
    assert box.execute("run_bash", {"command": "echo hi"}).is_error is True
    # ...but reads still work
    (tmp_path / "r.txt").write_text("ok")
    assert "ok" in box.execute("read_file", {"path": "r.txt"}).output


def test_edit_ambiguous_match_errors(tmp_path):
    (tmp_path / "f.txt").write_text("a\na\n")
    box = ToolBox(str(tmp_path))
    res = box.execute("edit_file", {"path": "f.txt", "old_string": "a", "new_string": "b"})
    assert res.is_error is True and "ambiguous" in res.output
    # replace_all resolves it
    ok = box.execute("edit_file", {"path": "f.txt", "old_string": "a",
                                   "new_string": "b", "replace_all": True})
    assert ok.is_error is False
    assert (tmp_path / "f.txt").read_text() == "b\nb\n"


def test_grep_finds_matches(tmp_path):
    (tmp_path / "one.py").write_text("import os\nTARGET = 1\n")
    (tmp_path / "two.txt").write_text("no match here\n")
    box = ToolBox(str(tmp_path))
    res = box.execute("grep", {"pattern": r"TARGET", "glob": "*.py"})
    assert "one.py:2:TARGET = 1" in res.output
    assert "two.txt" not in res.output


def test_run_bash_captures_output(tmp_path):
    box = ToolBox(str(tmp_path))
    res = box.execute("run_bash", {"command": "echo hello-agent"})
    assert res.is_error is False
    assert "hello-agent" in res.output


def test_schemas_respect_permissions():
    names = lambda tools: {t["name"] for t in tools}
    full = names(tool_schemas(allow_write=True, allow_bash=True))
    assert {"read_file", "list_dir", "grep", "write_file", "edit_file", "run_bash"} <= full
    ro = names(tool_schemas(allow_write=False, allow_bash=False))
    assert ro == {"read_file", "list_dir", "grep"}
