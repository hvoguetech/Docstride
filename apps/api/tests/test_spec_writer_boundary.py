"""freestyle-svc → Atlas boundary guard (atlas #626): the VM agent's frames may only cross as a fixed
primitive shape — {type, text, tool, target, role}. This keeps a future agent-harness swap (Claude Code
→ OpenCode) a driver-only change: no SDK-specific object ever enters Atlas."""

from app.services.spec_writer_sdk import _normalize_frames, _FRAME_KEYS


def test_normalize_frames_whitelists_primitive_keys_only():
    raw = [
        {"type": "text", "text": "hello", "sdk_message": {"role": "assistant", "content": [{"type": "text"}]}},
        {"type": "tool_call", "tool": "mcp__atlas__read", "target": "spec.md", "payload": {"raw": [1, 2, 3]}},
        {"type": "thinking", "text": "…", "signature": "abc", "usage": {"tokens": 5}},
    ]
    out = _normalize_frames(raw)
    # Every kept frame has ONLY whitelisted keys, and no nested/SDK object survives.
    for f in out:
        assert set(f).issubset(set(_FRAME_KEYS))
        assert all(isinstance(v, (str, int, float, bool)) or v is None for v in f.values())
    assert out[0] == {"type": "text", "text": "hello"}
    assert out[1] == {"type": "tool_call", "tool": "mcp__atlas__read", "target": "spec.md"}
    assert out[2] == {"type": "thinking", "text": "…"}


def test_normalize_frames_drops_junk_and_typeless():
    # non-dict entries, and dicts with no `type`, are dropped entirely.
    assert _normalize_frames(["str", 5, None, {"tool": "x"}, {"type": "text", "text": "ok"}]) == [
        {"type": "text", "text": "ok"}]
    assert _normalize_frames(None) == []
    assert _normalize_frames([]) == []
