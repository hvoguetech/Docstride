"""Deterministic tests for the policy broker — the enforcement brain, proven WITHOUT any live agent.

Run: `python3 test_policy.py` (pure stdlib) from broker/tests, or with pytest. These lock the
invariant the whole thesis rests on: an out-of-policy tool call is blocked with a specific, actionable
reason — identically no matter which agent produced the call.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # broker/ on path

from policy import Policy, ToolCall  # noqa: E402


def _p(**kw):
    return Policy(**kw)


def test_deny_list_blocks():
    d = _p(deny_tools=["merge_pr"]).decide(ToolCall("merge_pr"))
    assert d.effect == "block" and "deny-list" in d.reason


def test_allow_list_blocks_unlisted():
    d = _p(allow_tools=["read_file", "edit_file"]).decide(ToolCall("run_command"))
    assert d.effect == "block" and "not in this agent's allowed tools" in d.reason


def test_allow_list_glob_allows():
    d = _p(allow_tools=["git_*"]).decide(ToolCall("git_commit"))
    assert d.allowed


def test_deny_path_blocks():
    d = _p(deny_paths=[".github/workflows/**"]).decide(
        ToolCall("write_file", {"path": ".github/workflows/ci.yml"}))
    assert d.effect == "block" and "protected path" in d.reason


def test_write_scope_blocks_outside():
    d = _p(write_paths=["src/**"]).decide(
        ToolCall("edit_file", {"path": "infra/main.tf"}))
    assert d.effect == "block" and "write scope" in d.reason


def test_write_scope_allows_inside():
    assert _p(write_paths=["src/**"]).decide(
        ToolCall("edit_file", {"path": "src/app.py"})).allowed


def test_host_egress_blocked():
    d = _p(allow_hosts=["pypi.org"]).decide(
        ToolCall("fetch", {"url": "https://evil.example.com/x"}))
    assert d.effect == "block" and "egress" in d.reason


def test_host_egress_allowed():
    assert _p(allow_hosts=["pypi.org"]).decide(
        ToolCall("fetch", {"url": "https://pypi.org/simple/requests"})).allowed


def test_budget_blocks_over():
    d = _p(max_cost_usd=5.0).decide(ToolCall("run_command"), spent_usd=5.01)
    assert d.effect == "block" and "budget" in d.reason


def test_require_approval_gate():
    d = _p(require_approval_tools=["open_pr"]).decide(ToolCall("open_pr"))
    assert d.effect == "require_approval" and "approval" in d.reason


def test_default_allow():
    assert _p().decide(ToolCall("read_file", {"path": "README.md"})).allowed


def test_deny_beats_allow():
    # deny-list wins even if the tool is also allow-listed
    d = _p(allow_tools=["merge_pr"], deny_tools=["merge_pr"]).decide(ToolCall("merge_pr"))
    assert d.effect == "block"


def test_from_dict_ignores_unknown_keys():
    p = Policy.from_dict({"agent": "x", "deny_tools": ["a"], "_comment": "ignored"})
    assert p.agent == "x" and p.deny_tools == ["a"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
    print(f"OK — {len(tests)} policy tests passed")
