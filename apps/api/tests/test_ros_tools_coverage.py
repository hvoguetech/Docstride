"""Agent-first P0.1 guard: the tool-enforcement map covers the whole MCP surface.

With AGENT_TOOL_ENFORCEMENT=enforce (the default), a bound agent's WRITE is refused unless its route
maps to an allow-listed ros tool. These tests parse apps/mcp/server.py and fail when:
  * an MCP tool makes a write call whose route isn't mapped (that tool would 403 for every agent);
  * a mapped route doesn't exist in the API (typo / renamed route → silently unenforced);
  * a built-in role grants a tool but not the other tools that tool's calls resolve to
    (e.g. create_task also POSTs /releases → create_release), so the tool would fail midway.

Pure static checks — no database."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.models.agent_definition import BUILTIN_AGENTS
from app.models.agent_role import BUILTIN_ROLES
from app.services import ros_tools

MCP_SERVER = Path(__file__).resolve().parents[2] / "mcp" / "server.py"
pytestmark = pytest.mark.skipif(not MCP_SERVER.exists(), reason="apps/mcp not present in this checkout")


def _render(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _mcp_calls() -> list[tuple[str, str, str, int]]:
    """(tool function, METHOD, /api/v1 path, line) for every literal `_request(...)` in the MCP server."""
    tree = ast.parse(MCP_SERVER.read_text())
    out: list[tuple[str, str, str, int]] = []

    class V(ast.NodeVisitor):
        def __init__(self):
            self.fn: list[str] = []

        def visit_FunctionDef(self, n):
            self.fn.append(n.name)
            self.generic_visit(n)
            self.fn.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, n):
            f = n.func
            if isinstance(f, ast.Name) and f.id == "_request" and len(n.args) >= 2:
                method = n.args[0].value if isinstance(n.args[0], ast.Constant) else None
                path = _render(n.args[1])
                if method and path and not path.startswith("{}"):
                    out.append((self.fn[-1] if self.fn else "?", method.upper(), "/api/v1" + path, n.lineno))
            self.generic_visit(n)

    V().visit(tree)
    return out


def _is_covered(method: str, path: str) -> bool:
    return (ros_tools.resolve_tool(method, path) is not None
            or (method, ros_tools.normalize(path)) in ros_tools.BASELINE)


def test_every_mcp_write_is_mapped():
    calls = _mcp_calls()
    assert len(calls) > 50, "MCP call extraction looks broken"
    missing = [f"{fn} {m} {p} (server.py:{ln})" for fn, m, p, ln in calls
               if m in ros_tools.WRITE_METHODS and not _is_covered(m, p)]
    assert not missing, "MCP writes not mapped in ros_tools (would 403 for bound agents):\n" + "\n".join(missing)


def test_every_mapped_route_exists_in_the_api():
    from fastapi.routing import APIRoute

    from app.main import app

    api = {(m, ros_tools.normalize(r.path)) for r in app.routes if isinstance(r, APIRoute) for m in r.methods}
    mapped = set(ros_tools.TOOL_ROUTES) | set(ros_tools.BASELINE)
    ghosts = sorted(f"{m} {p}" for m, p in mapped if (m, p) not in api)
    assert not ghosts, "ros_tools maps routes that don't exist in the API:\n" + "\n".join(ghosts)


def test_builtin_roles_and_agents_grant_each_tools_dependencies():
    # The governed tools each MCP tool's calls resolve to (beyond itself).
    deps: dict[str, set[str]] = {}
    for fn, m, p, _ in _mcp_calls():
        tool = ros_tools.resolve_tool(m, p)
        if tool and tool != fn:
            deps.setdefault(fn, set()).add(tool)
    grants = [(f"role {k}", r.get("capabilities") or []) for k, r in BUILTIN_ROLES.items()]
    grants += [(f"agent {k}", a.get("tool_policy") or []) for k, a in BUILTIN_AGENTS.items()]
    problems = []
    for who, tools in grants:
        caps = set(tools)
        for tool in caps:
            lacking = deps.get(tool, set()) - caps
            if lacking:
                problems.append(f"{who}: {tool} also needs {sorted(lacking)}")
    assert not problems, "\n".join(problems)
