"""The MCP README's "All tools" list matches the tools apps/api/app/mcp_server.py registers (agent-safety
hardening E6) — so agent docs can't drift from the real catalogue again."""
from __future__ import annotations

import pathlib
import re

import pytest


def test_readme_lists_every_mcp_tool():
    root = pathlib.Path(__file__).resolve().parents[3]
    server, readme = root / "apps/api/app/mcp_server.py", root / "docs/MCP.md"
    if not server.exists() or not readme.exists():
        pytest.skip("MCP sources not mounted")
    tools = set(re.findall(r'@mcp\.tool\(\)\s*\n(?:async )?def (\w+)\(', server.read_text()))
    block = re.search(r"<!-- tools:start -->(.*?)<!-- tools:end -->", readme.read_text(), re.S)
    assert block, "README is missing the <!-- tools:start --> … <!-- tools:end --> list"
    listed = set(re.findall(r"`(\w+)`", block.group(1)))
    assert listed == tools, (f"README tool list out of date — missing: {sorted(tools - listed)}, "
                             f"stale: {sorted(listed - tools)}")
