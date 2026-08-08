"""Claude Code transcript JSONL parser.

Pure, dependency-free (stdlib ``json`` only) parser that turns a Claude Code
session transcript (one JSON object per line, as written under
``~/.claude/projects/<slug>/<session>.jsonl``) into an ordered list of
normalized events ready to become :class:`AgentTraceEvent` rows.

Ground truth (observed line shapes)
------------------------------------
Each line is one JSON object. The ones we care about:

* ``{"type":"assistant", "message":{"role":"assistant",
   "content":[ <blocks> ], "model":..., "usage":{...}}, "uuid":...,
   "parentUuid":..., "isSidechain":bool, "timestamp":..., ...}``
  where ``<blocks>`` are content blocks of type ``text`` / ``thinking`` /
  ``tool_use`` (``{name, input}``).

* ``{"type":"user", "message":{"role":"user", "content": <str | [blocks]>},
   "uuid":..., "parentUuid":..., "isSidechain":bool, ...}``
  A string ``content`` is a real human prompt. An array ``content`` carries
  ``tool_result`` blocks (``{tool_use_id, content, is_error}``) where
  ``content`` is itself a string OR a list of ``{type:"text", text}`` /
  ``{type:"image", ...}`` blocks. Plain ``text`` blocks may also appear in the
  array (synthetic / injected user text).

Other top-level types (``system``, ``attachment``, ``file-history-snapshot``,
``permission-mode``, ``mode``, ``ai-title``, ``queue-operation``, ...) carry no
timeline event and are skipped.

Output event shape
------------------
Each emitted event is a plain ``dict`` with at least ``type`` (one of
``agent_trace.EVENT_TYPES``), ``role``, and ``source='transcript'``. Optional
keys: ``text``, ``tool_name``, ``payload``, ``tokens``, ``timestamp``,
``is_error``, ``tool_use_id``, ``uuid``, ``parent`` (transcript ``parentUuid``
of a sidechain/subagent line, to be resolved to ``parent_event_id`` later),
``model``, ``turn_index`` (0-based assistant-turn ordinal; one model response =
one turn, its results attributed to the same turn).

The parser is deliberately defensive: any line that fails to parse, or any
block of an unknown shape, is skipped rather than raising.
"""

from __future__ import annotations

import json
import os
from typing import Any, Iterable

try:  # Keep importable both as a package module and standalone (__main__).
    from ..models.agent_trace import EVENT_TYPES
except Exception:  # pragma: no cover - fallback when run as a script
    EVENT_TYPES = (
        "message",
        "thinking",
        "tool_use",
        "tool_result",
        "error",
        "subagent",
        "context_snapshot",
    )

SOURCE = "transcript"

# A user message whose text starts with this marker is an ESC interrupt, not a
# fresh instruction: Claude Code writes "[Request interrupted by user]" /
# "[Request interrupted by user for tool use]" when the human stops a turn.
INTERRUPT_MARKER = "[Request interrupted by user"


def classify_user_message(text: str, *, is_first: bool) -> str:
    """Sub-classify a human ``message`` event into a ``MESSAGE_SUBTYPES`` value.

    ``kickoff``   — the opening ask of the run (the first human prompt).
    ``steer``     — a mid-run direction / course-correction.
    ``interrupt`` — an ESC stop (``[Request interrupted by user…]``); never a kickoff.

    ``is_first`` should be True only until a kickoff has been seen in the run, so
    an interrupt that precedes the first real prompt doesn't consume the kickoff.
    """
    if text and text.lstrip().startswith(INTERRUPT_MARKER):
        return "interrupt"
    return "kickoff" if is_first else "steer"

# Top-level line types that carry no timeline event.
_SKIP_LINE_TYPES = {
    "system",
    "attachment",
    "file-history-snapshot",
    "permission-mode",
    "mode",
    "ai-title",
    "last-prompt",
    "queue-operation",
    "summary",
}


def _coalesce_text(content: Any) -> str:
    """Flatten a tool_result / message ``content`` field to a single string.

    Handles the three observed shapes: a bare string, a list of block dicts
    (``{type:"text", text}`` and friends), or anything else (JSON-dumped).
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = block.get("type")
                if btype == "text" and isinstance(block.get("text"), str):
                    parts.append(block["text"])
                elif btype == "image":
                    parts.append("[image]")
                elif btype == "tool_reference":
                    name = block.get("name") or block.get("tool_use_id") or ""
                    parts.append(f"[tool_reference {name}]".strip())
                elif "text" in block and isinstance(block["text"], str):
                    parts.append(block["text"])
                else:
                    # Unknown block type: keep something rather than crash.
                    parts.append(json.dumps(block, ensure_ascii=False))
            # else: silently drop non-str/non-dict garbage
        return "\n".join(p for p in parts if p)
    # Some other JSON scalar/object.
    try:
        return json.dumps(content, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(content)


def _extract_tokens(usage: Any) -> int | None:
    """Sum the meaningful token counts from an assistant ``usage`` block."""
    if not isinstance(usage, dict):
        return None
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    )
    total = 0
    seen = False
    for k in keys:
        v = usage.get(k)
        if isinstance(v, (int, float)):
            total += int(v)
            seen = True
    return total if seen else None


def _extract_token_split(usage: Any) -> dict | None:
    """Per-type token counts from an assistant ``usage`` block (input/output/cache),
    preserved so a run's cache-hit ratio and exact cost can be computed. None when the
    block carries no recognized counts."""
    if not isinstance(usage, dict):
        return None

    def _int(k: str) -> int:
        v = usage.get(k)
        return int(v) if isinstance(v, (int, float)) else 0

    split = {
        "input": _int("input_tokens"),
        "output": _int("output_tokens"),
        "cache_creation": _int("cache_creation_input_tokens"),
        "cache_read": _int("cache_read_input_tokens"),
    }
    return split if any(split.values()) else None


def _extract_decision(line: dict) -> dict | None:
    """Structured AskUserQuestion result from a user line's top-level ``toolUseResult``.

    Claude Code writes the answered question(s) as ``toolUseResult = {questions, answers,
    annotations}`` on the *line* — NOT inside ``message.content`` (which only holds a lossy prose
    summary). ``questions`` carries the full options (label/description/preview) and ``answers``
    maps each question text to the chosen value, so this single object is enough to reconstruct
    the decision losslessly. Returns ``None`` for any other tool_result (Bash stdout, etc.)."""
    tur = line.get("toolUseResult")
    if not isinstance(tur, dict):
        return None
    questions = tur.get("questions")
    answers = tur.get("answers")
    if not isinstance(questions, list) or not isinstance(answers, dict):
        return None
    return {
        "questions": questions,
        "answers": answers,
        "annotations": tur.get("annotations") if isinstance(tur.get("annotations"), dict) else {},
    }


def _base_event(line: dict, role: str, etype: str) -> dict:
    """Build the common envelope shared by every event from a line."""
    ev: dict[str, Any] = {
        "type": etype,
        "role": role,
        "source": SOURCE,
    }
    ts = line.get("timestamp")
    if ts:
        ev["timestamp"] = ts
    uuid = line.get("uuid")
    if uuid:
        ev["uuid"] = uuid
    # Carry a parent marker for sidechain / subagent nesting; the caller maps
    # this transcript parentUuid to parent_event_id once ids are assigned.
    if line.get("isSidechain") and line.get("parentUuid"):
        ev["parent"] = line["parentUuid"]
    return ev


def _parse_assistant(line: dict) -> list[dict]:
    msg = line.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")
    if not isinstance(content, list):
        return []

    model = msg.get("model")
    tokens = _extract_tokens(msg.get("usage"))
    token_split = _extract_token_split(msg.get("usage"))
    events: list[dict] = []

    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")

        if btype == "text":
            text = block.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            ev = _base_event(line, "assistant", "message")
            ev["text"] = text
        elif btype == "thinking":
            text = block.get("thinking")
            if not isinstance(text, str) or not text.strip():
                continue
            ev = _base_event(line, "assistant", "thinking")
            ev["text"] = text
        elif btype == "tool_use":
            ev = _base_event(line, "assistant", "tool_use")
            ev["tool_name"] = block.get("name")
            ev["payload"] = block.get("input")
            tool_id = block.get("id")
            if tool_id:
                ev["tool_use_id"] = tool_id
        else:
            # redacted_thinking, server_tool_use, unknown: skip.
            continue

        if model:
            ev["model"] = model
        events.append(ev)

    # `usage` is reported once per assistant TURN, not per content block. Attribute
    # it to a SINGLE event (the turn's first block) so summing event tokens across
    # the run yields the true per-turn total. The previous per-block assignment
    # multiply-counted any turn with >1 block (e.g. thinking + text + tool_use),
    # inflating AgentRun.total_tokens (runs.ingest_transcript sums event tokens).
    if tokens is not None and events:
        events[0]["tokens"] = tokens
    # Attribute the per-type split to the same single event as the summed tokens, so a
    # run-level sum over events reconstructs the true per-type totals (not multiply-counted).
    if token_split is not None and events:
        events[0]["token_split"] = token_split

    return events


def _parse_user(line: dict, tool_names: dict[str, str]) -> list[dict]:
    """Parse a user line.

    ``tool_names`` maps ``tool_use_id`` -> tool name, populated as we walk the
    transcript in order, so tool_result events can resolve their originating
    tool.
    """
    msg = line.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")

    # Real human prompt: content is a bare string.
    if isinstance(content, str):
        if not content.strip():
            return []
        ev = _base_event(line, "user", "message")
        ev["text"] = content
        return [ev]

    if not isinstance(content, list):
        return []

    events: list[dict] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")

        if btype == "tool_result":
            is_error = bool(block.get("is_error"))
            etype = "error" if is_error else "tool_result"
            ev = _base_event(line, "tool", etype)
            ev["text"] = _coalesce_text(block.get("content"))
            tool_id = block.get("tool_use_id")
            if tool_id:
                ev["tool_use_id"] = tool_id
                name = tool_names.get(tool_id)
                if name:
                    ev["tool_name"] = name
            ev["is_error"] = is_error
            # AskUserQuestion decision capture: read the self-contained structured result off the
            # line (options + choice + annotations) and ride it along for lossless Decision
            # capture at ingest. Absent/other tools → no-op.
            decision = _extract_decision(line)
            if decision is not None:
                ev["decision"] = decision
            events.append(ev)
        elif btype == "text":
            text = block.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            ev = _base_event(line, "user", "message")
            ev["text"] = text
            events.append(ev)
        # image / other injected blocks in a user array: skip.

    return events


def _iter_lines(path_or_text: str) -> Iterable[str]:
    """Yield raw JSONL lines from a file path or an in-memory transcript string."""
    looks_like_path = (
        ("\n" not in path_or_text)
        and len(path_or_text) < 4096
        and os.path.exists(path_or_text)
    )
    if looks_like_path:
        with open(path_or_text, "r", encoding="utf-8") as fh:
            for line in fh:
                yield line
    else:
        for line in path_or_text.splitlines():
            yield line


def parse_transcript(path_or_text: str) -> list[dict]:
    """Parse a Claude Code transcript into ordered normalized events.

    ``path_or_text`` may be a filesystem path to a ``.jsonl`` transcript or the
    raw transcript text itself. Returns events in transcript order; each event
    is a dict whose ``type`` is one of :data:`EVENT_TYPES`. Unknown or
    malformed lines are skipped (never raises on bad input).
    """
    events: list[dict] = []
    tool_names: dict[str, str] = {}  # tool_use_id -> tool name (forward fill)
    # Turn index: one assistant model response = one turn. Claude Code streams a single
    # turn across SEVERAL JSONL lines (thinking / text / tool_use land on separate lines
    # that share one ``message.id``), so a turn boundary is a CHANGE in message.id — NOT
    # each assistant line (that over-counts ~3×). Every event of a turn carries its
    # index; the tool_results / user events that follow are attributed to the turn that
    # issued them (the current counter), so a turn spans "assistant acts → tool results
    # come back". max(turn_index)+1 is the run's turn count (turns-per-run); repetition
    # of a step across turns is the loop/churn signal. Starts at -1 so the first turn is 0.
    turn = -1
    last_msg_id: str | None = None

    for raw in _iter_lines(path_or_text):
        raw = raw.strip()
        if not raw:
            continue
        try:
            line = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(line, dict):
            continue

        ltype = line.get("type")
        if ltype in _SKIP_LINE_TYPES:
            continue

        try:
            if ltype == "assistant":
                msg = line.get("message")
                msg_id = msg.get("id") if isinstance(msg, dict) else None
                # New turn only when message.id changes (a split turn keeps its index).
                # A missing id can't be de-duplicated, so treat it as its own turn.
                if msg_id is None or msg_id != last_msg_id:
                    turn += 1
                    last_msg_id = msg_id
                new = _parse_assistant(line)
                # Register tool_use ids so later tool_results can resolve names.
                for ev in new:
                    ev["turn_index"] = turn
                    if ev["type"] == "tool_use" and ev.get("tool_use_id") and ev.get("tool_name"):
                        tool_names[ev["tool_use_id"]] = ev["tool_name"]
                events.extend(new)
            elif ltype == "user":
                new = _parse_user(line, tool_names)
                # Results / steers belong to the current (issuing) turn; a human
                # kickoff before any assistant turn is turn 0.
                cur = turn if turn >= 0 else 0
                for ev in new:
                    ev["turn_index"] = cur
                events.extend(new)
            # else: unknown top-level type -> skip
        except Exception:
            # Never let one bad line kill the whole parse.
            continue

    # Sanity: drop anything that somehow escaped the vocabulary.
    events = [e for e in events if e.get("type") in EVENT_TYPES]

    # Sub-classify human message events in transcript order: the first non-interrupt
    # user prompt is the kickoff, later ones are steers, interrupt markers are
    # interrupts. Lets callers cleanly separate the directions given during a run.
    seen_kickoff = False
    for e in events:
        if e.get("type") == "message" and e.get("role") == "user":
            subtype = classify_user_message(e.get("text") or "", is_first=not seen_kickoff)
            e["message_subtype"] = subtype
            if subtype == "kickoff":
                seen_kickoff = True

    return events


# --------------------------------------------------------------------------- #
# Inline self-tests + smoke test (run: python -m app.services.transcript_parser)
# --------------------------------------------------------------------------- #
def _self_test() -> None:
    sample = "\n".join(
        [
            json.dumps({"type": "user", "message": {"role": "user", "content": "hello there"},
                        "uuid": "u1", "timestamp": "2026-06-15T00:00:00Z"}),
            json.dumps({"type": "assistant", "uuid": "a1", "timestamp": "2026-06-15T00:00:01Z",
                        "message": {"role": "assistant", "model": "claude-opus-4-8",
                                    "usage": {"input_tokens": 10, "output_tokens": 5,
                                              "cache_read_input_tokens": 3},
                                    "content": [
                                        {"type": "thinking", "thinking": "let me think"},
                                        {"type": "text", "text": "Sure!"},
                                        {"type": "tool_use", "id": "t1", "name": "Bash",
                                         "input": {"command": "ls"}},
                                    ]}}),
            json.dumps({"type": "user", "uuid": "u2",
                        "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": "t1",
                             "content": [{"type": "text", "text": "file.txt"}]},
                        ]}}),
            json.dumps({"type": "user", "uuid": "u3",
                        "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": "tX",
                             "is_error": True, "content": "boom"},
                        ]}}),
            json.dumps({"type": "system", "content": "ignored"}),
            "{ this is not valid json",
            "",
        ]
    )
    events = parse_transcript(sample)
    types = [e["type"] for e in events]
    assert types == ["message", "thinking", "message", "tool_use", "tool_result", "error"], types
    assert events[0]["role"] == "user" and events[0]["text"] == "hello there"
    assert events[1]["type"] == "thinking" and events[1]["role"] == "assistant"
    assert events[3]["tool_name"] == "Bash" and events[3]["payload"] == {"command": "ls"}
    # usage is attributed once per turn, to the turn's first block (the thinking
    # event here), NOT to every block — so the run-level sum isn't multiply-counted.
    assert events[1]["tokens"] == 18  # 10 + 5 + 3
    assert "tokens" not in events[2] and "tokens" not in events[3]
    assert sum(e.get("tokens", 0) for e in events[1:4]) == 18  # whole turn counted once
    assert events[3]["model"] == "claude-opus-4-8"
    assert events[4]["tool_name"] == "Bash"  # resolved via tool_use_id
    assert events[4]["text"] == "file.txt"
    assert events[5]["type"] == "error" and events[5]["is_error"] is True
    assert all(e["source"] == "transcript" for e in events)
    # message_subtype: only human message events carry it; the first is the kickoff.
    assert events[0]["message_subtype"] == "kickoff"
    assert "message_subtype" not in events[1]  # assistant thinking
    assert "message_subtype" not in events[4]  # tool_result
    # turn_index: kickoff + the single assistant turn + its results are all turn 0.
    assert all(e.get("turn_index") == 0 for e in events), [e.get("turn_index") for e in events]

    # turn_index increments once per assistant response; a turn spans "assistant acts
    # -> tool result comes back", so the result shares the issuing turn's index.
    turns_sample = "\n".join(
        [
            json.dumps({"type": "user", "uuid": "t0",
                        "message": {"role": "user", "content": "go"}}),
            json.dumps({"type": "assistant", "uuid": "tA",
                        "message": {"role": "assistant", "content": [
                            {"type": "tool_use", "id": "x1", "name": "Edit",
                             "input": {"file_path": "a.py"}}]}}),
            json.dumps({"type": "user", "uuid": "tR",
                        "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": "x1", "content": "ok"}]}}),
            json.dumps({"type": "assistant", "uuid": "tB",
                        "message": {"role": "assistant", "content": [
                            {"type": "text", "text": "done"}]}}),
        ]
    )
    tevents = parse_transcript(turns_sample)
    tidx = [e["turn_index"] for e in tevents]
    assert tidx == [0, 0, 0, 1], tidx  # kickoff, turn-0 tool_use, turn-0 result, turn-1 text
    assert max(e["turn_index"] for e in tevents) + 1 == 2  # two assistant turns

    # A single assistant turn streamed across lines (shared message.id) stays ONE turn;
    # a new message.id starts the next turn.
    split_sample = "\n".join(
        [
            json.dumps({"type": "assistant", "uuid": "s1",
                        "message": {"role": "assistant", "id": "msg_A",
                                    "content": [{"type": "thinking", "thinking": "hmm"}]}}),
            json.dumps({"type": "assistant", "uuid": "s2",
                        "message": {"role": "assistant", "id": "msg_A",
                                    "content": [{"type": "tool_use", "id": "y1", "name": "Bash",
                                                 "input": {"command": "ls"}}]}}),
            json.dumps({"type": "assistant", "uuid": "s3",
                        "message": {"role": "assistant", "id": "msg_B",
                                    "content": [{"type": "text", "text": "next turn"}]}}),
        ]
    )
    sidx = [e["turn_index"] for e in parse_transcript(split_sample)]
    assert sidx == [0, 0, 1], sidx  # thinking + tool_use share msg_A (turn 0); text is msg_B (turn 1)

    # Classification across a multi-prompt run: kickoff -> steer, interrupt marker.
    convo = "\n".join(
        [
            json.dumps({"type": "user", "uuid": "c1",
                        "message": {"role": "user", "content": "build the thing"}}),
            json.dumps({"type": "user", "uuid": "c2",
                        "message": {"role": "user", "content": "actually, use Postgres"}}),
            json.dumps({"type": "user", "uuid": "c3",
                        "message": {"role": "user",
                                    "content": "[Request interrupted by user for tool use]"}}),
            json.dumps({"type": "user", "uuid": "c4",
                        "message": {"role": "user", "content": "add tests too"}}),
        ]
    )
    subs = [e["message_subtype"] for e in parse_transcript(convo)]
    assert subs == ["kickoff", "steer", "interrupt", "steer"], subs
    assert classify_user_message("hi", is_first=True) == "kickoff"
    assert classify_user_message("hi", is_first=False) == "steer"
    assert classify_user_message("[Request interrupted by user]", is_first=True) == "interrupt"

    # AskUserQuestion decision capture: the structured {questions, answers, annotations} rides on
    # the line's top-level toolUseResult (NOT message.content), and is attached to the tool_result
    # event as ``decision`` for lossless Decision capture at ingest.
    auq = "\n".join(
        [
            json.dumps({"type": "assistant", "uuid": "q1",
                        "message": {"role": "assistant", "id": "m1", "content": [
                            {"type": "tool_use", "id": "tu1", "name": "AskUserQuestion",
                             "input": {"questions": [{"question": "DB?", "header": "Store",
                                                      "options": [{"label": "Postgres"}, {"label": "SQLite"}]}]}}]}}),
            json.dumps({"type": "user", "uuid": "q2",
                        "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": "tu1",
                             "content": "Your questions have been answered: \"DB?\"=\"Postgres\"."}]},
                        "toolUseResult": {
                            "questions": [{"question": "DB?", "header": "Store",
                                           "options": [{"label": "Postgres"}, {"label": "SQLite"}]}],
                            "answers": {"DB?": "Postgres"},
                            "annotations": {}}}),
        ]
    )
    aevents = parse_transcript(auq)
    tr = next(e for e in aevents if e["type"] == "tool_result")
    assert tr["tool_name"] == "AskUserQuestion", tr.get("tool_name")
    assert tr["decision"]["answers"] == {"DB?": "Postgres"}, tr.get("decision")
    assert tr["decision"]["questions"][0]["options"][0]["label"] == "Postgres"
    # A plain Bash tool_result (toolUseResult without questions/answers) carries no decision.
    plain = "\n".join([
        json.dumps({"type": "user", "uuid": "p1",
                    "message": {"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": "b1", "content": "ok"}]},
                    "toolUseResult": {"stdout": "ok", "stderr": ""}}),
    ])
    assert "decision" not in parse_transcript(plain)[0], "bash result must not carry a decision"

    print("self-test: OK ({} events)".format(len(events)))


if __name__ == "__main__":
    import sys
    from collections import Counter

    _self_test()

    default_dir = os.path.expanduser(
        "~/.claude/projects/-Users-marutsingh-hvogue-ai-enalbed-git-project-management"
    )
    target = sys.argv[1] if len(sys.argv) > 1 else None
    if target is None and os.path.isdir(default_dir):
        jsonls = [
            os.path.join(default_dir, f)
            for f in os.listdir(default_dir)
            if f.endswith(".jsonl")
        ]
        if jsonls:
            target = max(jsonls, key=os.path.getmtime)

    if target and os.path.exists(target):
        evts = parse_transcript(target)
        hist = Counter(e["type"] for e in evts)
        roles = Counter(e["role"] for e in evts)
        tool_hist = Counter(
            e.get("tool_name") for e in evts if e["type"] == "tool_use"
        )
        print(f"\nParsed: {target}")
        print(f"total events: {len(evts)}")
        print("type histogram:")
        for t, n in hist.most_common():
            print(f"  {t:16s} {n}")
        print("role histogram:")
        for r, n in roles.most_common():
            print(f"  {str(r):16s} {n}")
        print("tool_use by tool:")
        for t, n in tool_hist.most_common():
            print(f"  {str(t):16s} {n}")
    else:
        print("no transcript found to smoke-test")
