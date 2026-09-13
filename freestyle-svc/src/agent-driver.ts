/**
 * In-VM agent driver (atlas #478) — the Python program that runs ONE spec-writer agent turn via the
 * Claude Agent SDK *inside* the Freestyle VM, where the repo checkout + tools live. `runAgentTurn`
 * (freestyle.ts) uploads this to the VM and execs it against a run-config JSON.
 *
 * Kept as an embedded string (not a .py file) so it's compiled into dist/ and always shipped in the
 * image — no Dockerfile copy step to keep in sync. It's Python; only `${` would interpolate in a TS
 * template literal, and the driver contains none (Python f-strings use `{}`), so this is safe.
 *
 * Contract — reads run-config JSON at argv[1]:
 *   { user_prompt, system_prompt, cwd, model, anthropic_api_key, allowed_tools[],
 *     execute_allow[], mcp_servers{}, max_turns, result_path }
 * Writes result JSON to result_path: { ok, spec, frames[], error }.
 * READ-ONLY by default: allowed_tools + a PreToolUse hook that denies mutating tools. `execute_allow`
 * is an explicit escape hatch — the exact tool names the hook may run even though they aren't
 * read-only (e.g. the connector run tool `mcp__connectors__ap_run_action`, atlas #506). Empty →
 * strictly read-only (the spec-writer default). The final spec is captured via an in-process
 * `emit_spec` tool (not scraped from prose).
 *
 * SDK option/hook shapes match the current Claude Agent SDK — pin to the installed version.
 */
export const AGENT_DRIVER_PY = String.raw`#!/usr/bin/env python3
"""In-VM spec-writer agent driver (atlas #478). Runs one turn via claude-agent-sdk, writes JSON."""
import asyncio, json, sys

_READ_PREFIXES = ("get_", "list_", "search", "read", "assemble_", "find_", "fetch")
_MUTATING = ("create", "update", "delete", "close", "add", "move", "set_", "write",
             "edit", "promote", "attach", "link", "comment", "transition", "mark_")


def _read_only(tool_name: str) -> bool:
    leaf = (tool_name or "").split("__")[-1].lower()
    if any(h in leaf for h in _MUTATING):
        return False
    return leaf in ("read", "grep", "glob") or leaf.startswith(_READ_PREFIXES)


def _text(msg) -> str:
    c = getattr(msg, "content", None)
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for b in c:
            if isinstance(b, dict):
                out.append(b.get("text", ""))
            else:
                out.append(getattr(b, "text", "") or "")
        return "".join(out)
    return ""


async def run(cfg: dict) -> dict:
    from claude_agent_sdk import (
        query, ClaudeAgentOptions, create_sdk_mcp_server, tool, HookMatcher,
    )
    frames = []
    captured = {}

    @tool("emit_spec", "Return the FINAL spec as markdown — use when WRITING or EDITING the spec. "
          "The document editor renders GitHub-flavored markdown, so the spec may include mermaid "
          "diagrams (a mermaid code fence), tables and > [!TIP] callouts where they make it clearer.",
          {"markdown": str})
    async def emit_spec(args):
        captured["spec"] = args.get("markdown", "")
        return {"content": [{"type": "text", "text": "spec captured"}]}

    @tool("propose_plan", "Propose an epic + user stories to decompose the spec into issues — use "
          "when the user asks to PLAN or break the spec down. Pass a JSON string: "
          '{"epic": {"title", "summary"}, "stories": [{"title", "summary"}]}.',
          {"plan_json": str})
    async def propose_plan(args):
        try:
            captured["plan"] = json.loads(args.get("plan_json") or "{}")
        except Exception:
            captured["plan"] = {"raw": args.get("plan_json") or ""}
        return {"content": [{"type": "text", "text": "plan captured"}]}

    emitter = create_sdk_mcp_server(name="spec", version="0.1.0", tools=[emit_spec, propose_plan])

    # Tools the hook may run despite not being read-only — an explicit, atlas-vetted allow-list
    # (e.g. the connector run tool). Empty → strictly read-only (spec-writer default).
    execute_allow = set(cfg.get("execute_allow") or [])

    async def pre_tool(input_data, tool_use_id, context):
        name = input_data.get("tool_name", "")
        allow = _read_only(name) or name in execute_allow
        frames.append({"type": "tool_call", "tool": name, "allowed": allow})
        if allow:
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "read-only spec writer; blocked mutating tool " + str(name),
        }}

    mcp = dict(cfg.get("mcp_servers") or {})
    mcp["spec"] = emitter

    session_id = {"v": cfg.get("resume") or ""}
    opt_kwargs = dict(
        model=cfg.get("model"),
        system_prompt={"type": "preset", "preset": "claude_code", "append": cfg.get("system_prompt", "")},
        allowed_tools=cfg.get("allowed_tools") or ["Read", "Grep", "Glob", "mcp__spec__emit_spec"],
        mcp_servers=mcp,
        cwd=cfg.get("cwd"),
        setting_sources=[],
        permission_mode="default",
        max_turns=int(cfg.get("max_turns", 12)),
        hooks={"PreToolUse": [HookMatcher(matcher="*", hooks=[pre_tool])]},
        # ANTHROPIC_BASE_URL routes the SDK's calls via the LiteLLM spend proxy (atlas #496) when
        # the caller passes anthropic_base_url + a workspace virtual key as anthropic_api_key.
        env={"ANTHROPIC_API_KEY": cfg.get("anthropic_api_key", ""),
             **({"ANTHROPIC_BASE_URL": cfg["anthropic_base_url"]} if cfg.get("anthropic_base_url") else {})},
    )
    # Multi-turn chat (atlas #480): resume the prior session so the agent keeps the conversation +
    # its context. Only valid in the SAME warm VM (the session files live on that VM's disk).
    if cfg.get("resume"):
        opt_kwargs["resume"] = cfg["resume"]
    opts = ClaudeAgentOptions(**opt_kwargs)

    async for msg in query(prompt=cfg["user_prompt"], options=opts):
        sid = getattr(msg, "session_id", None) or (msg.get("session_id") if isinstance(msg, dict) else None)
        if sid:
            session_id["v"] = sid
        t = _text(msg)
        if t:
            frames.append({"type": "text", "text": t})
    # ok = the turn COMPLETED (spec/plan optional — a pure-answer turn is valid for the router). The
    # caller decides what to do with spec / plan / the reply text.
    return {"ok": True, "spec": captured.get("spec", ""), "plan": captured.get("plan"),
            "frames": frames, "session_id": session_id["v"], "error": None}


def main():
    cfg = json.load(open(sys.argv[1]))
    try:
        out = asyncio.run(run(cfg))
    except Exception as e:  # noqa: BLE001 — surface any failure as a result, not a crash
        out = {"ok": False, "spec": "", "frames": [], "error": type(e).__name__ + ": " + str(e)}
    with open(cfg["result_path"], "w") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main()
`;
