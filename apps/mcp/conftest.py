"""Test fixtures for the GPM MCP server.

The server imports ``from mcp.server.fastmcp import FastMCP`` at module load. The
real ``mcp`` package requires Python 3.10+, so on older test interpreters (and to
keep the unit tests dependency-free — these tests only exercise the HTTP-wrapper
logic, not the MCP transport) we install a tiny stub for ``mcp.server.fastmcp``
*before* ``server`` is imported. The stub's ``FastMCP.tool()`` is an identity
decorator, so each ``@mcp.tool()`` function stays directly callable as a plain
function in the tests.
"""

import sys
import types


def _install_mcp_stub() -> None:
    if "mcp.server.fastmcp" in sys.modules:
        return

    class _StubFastMCP:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, *args, **kwargs):
            def _decorator(fn):
                return fn

            return _decorator

        def run(self, *args, **kwargs):  # pragma: no cover - never called in tests
            raise RuntimeError("FastMCP.run() should not be invoked in unit tests")

    mcp_mod = types.ModuleType("mcp")
    server_mod = types.ModuleType("mcp.server")
    fastmcp_mod = types.ModuleType("mcp.server.fastmcp")
    fastmcp_mod.FastMCP = _StubFastMCP
    server_mod.fastmcp = fastmcp_mod
    mcp_mod.server = server_mod

    sys.modules.setdefault("mcp", mcp_mod)
    sys.modules.setdefault("mcp.server", server_mod)
    sys.modules.setdefault("mcp.server.fastmcp", fastmcp_mod)


_install_mcp_stub()
