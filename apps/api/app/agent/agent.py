"""Coding agent — an autonomous tool-using loop on the Anthropic SDK.

This is the in-process cousin of the CLI agents this platform already dispatches
work to (see services/agent_dispatch.py): "Claude Code, as a module." The model is
given file/shell tools (tools.py) scoped to one workspace directory, and it iterates —
reading, editing, running commands — until it answers in plain text.

Architecture mirrors services/known_issue_agent.py:
- ``_chat`` is the single LLM seam (lazy anthropic import). Tests monkeypatch it, so the
  whole loop runs offline against a temp dir with a scripted model.
- ``is_enabled()`` gates on the platform key + master switch; per-call keys override.
- the loop is step-capped and forces a final summary if the model won't stop.

Alternative foundation: the official ``claude-agent-sdk`` runs the *actual* Claude Code
harness (subagents, MCP, hooks) but needs the Node Claude Code runtime as a subprocess.
This module stays pure-Python and depends only on ``anthropic`` (already a project dep).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from ..core.config import settings
from .prompts import build_system_prompt
from .tools import ToolBox, tool_schemas

logger = logging.getLogger(__name__)

# on_event callback signature: (kind, payload). kind ∈ {"text", "tool", "result"}.
EventFn = Callable[[str, object], None]


def is_enabled() -> bool:
    """True when the agent may call the model using the PLATFORM env key (master switch +
    key present). A per-call ``api_key`` in AgentConfig can enable it independently."""
    return bool(settings.CODING_AGENT_ENABLED and settings.ANTHROPIC_API_KEY)


@dataclass
class AgentConfig:
    workdir: str = "."
    model: Optional[str] = None            # defaults to settings.CODING_AGENT_MODEL
    max_steps: Optional[int] = None        # defaults to settings.CODING_AGENT_MAX_STEPS
    max_tokens: Optional[int] = None       # defaults to settings.CODING_AGENT_MAX_TOKENS
    allow_write: bool = True
    allow_bash: bool = True
    bash_timeout: Optional[int] = None     # defaults to settings.CODING_AGENT_BASH_TIMEOUT
    api_key: Optional[str] = None          # overrides the platform key (e.g. a workspace BYO key)
    system_prompt: Optional[str] = None    # override the built-in prompt entirely


@dataclass
class ToolCall:
    name: str
    input: dict
    output: str
    is_error: bool


@dataclass
class AgentResult:
    text: str                              # final plain-text answer from the model
    steps: int                             # model turns taken
    stop_reason: str                       # "end_turn" | "max_steps" | "max_tokens" | …
    tool_calls: List[ToolCall] = field(default_factory=list)
    messages: List[dict] = field(default_factory=list)  # full transcript (for continuation)


def _chat(
    messages: List[dict],
    *,
    system: str,
    tools: List[dict],
    model: str,
    max_tokens: int,
    api_key: str,
) -> dict:
    """One model turn → normalized ``{text, tool_uses:[{id,name,input}], stop_reason}``.

    The only place the anthropic client is touched. Imported lazily so the app and test
    suite run without the package; monkeypatched in tests to script the loop offline.
    """
    import anthropic  # lazy: only needed when actually calling the model

    client = anthropic.Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        tools=tools,
        messages=messages,
    )
    text_parts: List[str] = []
    tool_uses: List[dict] = []
    for block in resp.content:
        btype = getattr(block, "type", None)
        if btype == "text":
            text_parts.append(block.text)
        elif btype == "tool_use":
            tool_uses.append({"id": block.id, "name": block.name, "input": block.input or {}})
    return {"text": "".join(text_parts), "tool_uses": tool_uses, "stop_reason": resp.stop_reason}


class CodingAgent:
    """A resumable coding session over one workspace. Call ``run()`` repeatedly to
    continue the same conversation (state lives in ``self.messages``)."""

    def __init__(self, config: Optional[AgentConfig] = None) -> None:
        self.config = config or AgentConfig()
        self.toolbox = ToolBox(
            self.config.workdir,
            allow_write=self.config.allow_write,
            allow_bash=self.config.allow_bash,
            bash_timeout=self.config.bash_timeout or settings.CODING_AGENT_BASH_TIMEOUT,
        )
        self.messages: List[dict] = []

    def run(self, prompt: str, *, on_event: Optional[EventFn] = None) -> AgentResult:
        cfg = self.config
        api_key = cfg.api_key or settings.ANTHROPIC_API_KEY
        if not (settings.CODING_AGENT_ENABLED and api_key):
            raise RuntimeError(
                "coding agent disabled: set ANTHROPIC_API_KEY (or AgentConfig.api_key) "
                "and CODING_AGENT_ENABLED"
            )
        model = cfg.model or settings.CODING_AGENT_MODEL
        max_steps = max(1, cfg.max_steps or settings.CODING_AGENT_MAX_STEPS)
        max_tokens = cfg.max_tokens or settings.CODING_AGENT_MAX_TOKENS
        system = cfg.system_prompt or build_system_prompt(
            self.toolbox.root, allow_write=cfg.allow_write, allow_bash=cfg.allow_bash
        )
        tools = tool_schemas(cfg.allow_write, cfg.allow_bash)

        self.messages.append({"role": "user", "content": prompt})
        tool_calls: List[ToolCall] = []
        final_text = ""
        stop_reason = "end_turn"
        steps = 0

        while steps < max_steps:
            steps += 1
            out = _chat(
                self.messages, system=system, tools=tools,
                model=model, max_tokens=max_tokens, api_key=api_key,
            )
            text = out.get("text") or ""
            tool_uses = out.get("tool_uses") or []
            stop_reason = out.get("stop_reason") or "end_turn"

            # Reconstruct the assistant turn so the transcript stays valid for the API:
            # a tool_use block must precede the tool_result that answers it.
            assistant_content: List[dict] = []
            if text:
                assistant_content.append({"type": "text", "text": text})
                if on_event:
                    on_event("text", text)
            for tu in tool_uses:
                assistant_content.append(
                    {"type": "tool_use", "id": tu["id"], "name": tu["name"], "input": tu.get("input") or {}}
                )
            self.messages.append({"role": "assistant", "content": assistant_content})

            if not tool_uses:
                final_text = text
                break

            results: List[dict] = []
            for tu in tool_uses:
                res = self.toolbox.execute(tu["name"], tu.get("input") or {})
                call = ToolCall(tu["name"], tu.get("input") or {}, res.output, res.is_error)
                tool_calls.append(call)
                if on_event:
                    on_event("tool", call)
                block = {"type": "tool_result", "tool_use_id": tu["id"], "content": res.output}
                if res.is_error:
                    block["is_error"] = True
                results.append(block)
            self.messages.append({"role": "user", "content": results})
        else:
            # Step budget exhausted while still calling tools — force a no-tools wrap-up.
            logger.info("coding agent hit max_steps=%d; forcing final summary", max_steps)
            out = _chat(
                self.messages + [{"role": "user", "content":
                                  "Step limit reached. Stop using tools and summarize what you did."}],
                system=system, tools=[], model=model, max_tokens=max_tokens, api_key=api_key,
            )
            final_text = out.get("text") or ""
            stop_reason = "max_steps"

        if on_event:
            on_event("result", final_text)
        return AgentResult(
            text=final_text, steps=steps, stop_reason=stop_reason,
            tool_calls=tool_calls, messages=self.messages,
        )


def run_agent(prompt: str, workdir: str = ".", **config_kwargs) -> AgentResult:
    """One-shot convenience: build a :class:`CodingAgent` and run a single prompt."""
    return CodingAgent(AgentConfig(workdir=workdir, **config_kwargs)).run(prompt)
