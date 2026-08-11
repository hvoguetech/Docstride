"""Broker CLI — invoke the policy decision from anywhere. Two modes:

  decide  — evaluate one tool call passed as JSON; print the decision; append to the ledger.
            $ python cli.py --policy policy.example.json decide '{"tool":"merge_pr","args":{}}'

  hook    — Claude Code PreToolUse hook: read Claude's PreToolUse JSON from stdin, map to a tool call,
            decide, log, and BLOCK by exiting 2 with the reason on stderr (Claude Code treats a
            non-zero PreToolUse hook as a block and surfaces stderr). Allow → exit 0. Codex/other
            agents can wrap the same CLI in their own pre-exec hook.
            $ ... | python cli.py --policy policy.example.json hook

This is the single enforcement entry point the MCP proxy and the agent hooks all share, so the policy
is identical no matter which agent produced the call.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from policy import Policy, ToolCall
from ledger import Ledger


def _load_policy(path: str) -> Policy:
    with open(path, encoding="utf-8") as f:
        return Policy.from_dict(json.load(f))


def _call_from_claude_stdin(data: dict) -> ToolCall:
    # Claude Code PreToolUse payload: {"tool_name": "...", "tool_input": {...}, ...}.
    return ToolCall(tool=data.get("tool_name") or data.get("tool") or "",
                    args=data.get("tool_input") or data.get("args") or {})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Atlas tool-access policy broker")
    ap.add_argument("--policy", required=True)
    ap.add_argument("--ledger", default="assurance-ledger.jsonl")
    ap.add_argument("--spent", type=float, default=0.0, help="running task cost (USD)")
    sub = ap.add_subparsers(dest="mode", required=True)
    d = sub.add_parser("decide"); d.add_argument("call", help="JSON: {tool, args}")
    sub.add_parser("hook")
    a = ap.parse_args(argv)

    policy = _load_policy(a.policy)
    ledger = Ledger(a.ledger)

    if a.mode == "decide":
        raw = json.loads(a.call)
        call = ToolCall(tool=raw.get("tool", ""), args=raw.get("args", {}))
    else:  # hook
        call = _call_from_claude_stdin(json.load(sys.stdin))

    decision = policy.decide(call, spent_usd=a.spent)
    ledger.record(agent=policy.agent, call=call, decision=decision, spent_usd=a.spent, ts=time.time())

    if a.mode == "decide":
        print(json.dumps({"effect": decision.effect, "reason": decision.reason}))
        return 0

    # hook mode: emit Claude Code's structured decision AND use exit code as the hard gate.
    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow" if decision.allowed else "deny",
        "permissionDecisionReason": decision.reason,
    }}
    print(json.dumps(out))
    if not decision.allowed:
        print(f"[Atlas policy] {decision.reason}", file=sys.stderr)
        return 2  # non-zero PreToolUse → Claude Code blocks the tool call
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
