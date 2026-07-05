"""In-process coding agent — a Claude Code-style autonomous tool loop.

The model is given a sandboxed file/shell toolset over one workspace directory and
iterates (read → edit → run → verify) until it answers. Built on the ``anthropic`` SDK
(already a project dependency); reuses ``ANTHROPIC_API_KEY``.

    from app.agent import run_agent
    result = run_agent("add a docstring to utils.py", workdir="/path/to/repo")
    print(result.text)

Or drive a multi-turn session:

    from app.agent import CodingAgent, AgentConfig
    agent = CodingAgent(AgentConfig(workdir=".", allow_bash=False))
    agent.run("find the auth middleware")
    agent.run("now add a rate-limit check to it")

Interactive REPL:  ``python -m app.agent [workdir]``  (see __main__.py).
"""

from .agent import (
    AgentConfig,
    AgentResult,
    CodingAgent,
    ToolCall,
    is_enabled,
    run_agent,
)
from .tools import ToolBox, ToolError, ToolResult, tool_schemas

__all__ = [
    "AgentConfig",
    "AgentResult",
    "CodingAgent",
    "ToolCall",
    "ToolBox",
    "ToolError",
    "ToolResult",
    "is_enabled",
    "run_agent",
    "tool_schemas",
]
