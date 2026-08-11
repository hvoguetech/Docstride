"""Policy-brokering MCP proxy (the production chokepoint) — skeleton for live-agent validation.

MCP is the vendor-neutral lever: Claude Code, Codex, and others all consume tools over MCP. This proxy
is itself an MCP server the agent connects to; it forwards to a DOWNSTREAM real-tools MCP server, but
runs every `tools/call` through the same `Policy.decide()` the tests + CLI use. Allowed calls are
forwarded and returned; blocked/approval-required calls never reach the real tool — the agent gets a
policy error with the reason, and every decision is written to the ledger.

Interception pattern (correct regardless of SDK version):
    agent → [this proxy: decide()] → (allow) downstream tool server → result
                                     (block) policy error, tool NOT executed
So a single policy governs any MCP-speaking agent identically. This is the crux of the cross-vendor
claim; validate it with a real Claude Code / Codex run (see broker/README.md).

Requires the MCP Python SDK (`pip install mcp`). SDK entry points evolve — pin to the installed
version when validating; the policy/ledger logic below is stable.
"""

from __future__ import annotations

import sys
import time

from policy import Policy, ToolCall
from ledger import Ledger


def build_proxy(policy: Policy, ledger: Ledger, downstream_cmd: list):
    """Wire an MCP server that brokers calls to a downstream tool server. Returns the server object;
    the caller runs it on stdio. Pseudocode against the mcp SDK — adapt to the pinned version."""
    from mcp.server import Server                          # type: ignore
    from mcp.client.stdio import stdio_client, StdioServerParameters  # type: ignore
    import mcp.types as t                                  # type: ignore

    server = Server("atlas-policy-broker")
    downstream = stdio_client(StdioServerParameters(command=downstream_cmd[0], args=downstream_cmd[1:]))

    @server.list_tools()
    async def list_tools():
        async with downstream as (r, w):
            return (await _session(r, w).list_tools()).tools   # expose the real tools unchanged

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        decision = policy.decide(ToolCall(name, arguments or {}))
        ledger.record(agent=policy.agent, call=ToolCall(name, arguments or {}),
                      decision=decision, ts=time.time())
        if not decision.allowed:
            # Tool is NOT executed. The agent receives the reason (and, for approval, must escalate).
            return [t.TextContent(type="text", text=f"[Atlas policy — {decision.effect}] {decision.reason}")]
        async with downstream as (r, w):
            result = await _session(r, w).call_tool(name, arguments)
            return result.content

    return server


def _session(read, write):
    from mcp import ClientSession  # type: ignore
    return ClientSession(read, write)


if __name__ == "__main__":
    print("This is a skeleton — see broker/README.md to run it against a real downstream MCP server "
          "and point Claude Code / Codex at it.", file=sys.stderr)
    raise SystemExit(1)
