"""Interactive REPL for the coding agent — ``python -m app.agent``.

    python -m app.agent                       # REPL in the current directory
    python -m app.agent /path/to/repo         # REPL in another workspace
    python -m app.agent -p "fix the bug" .     # one-shot, print the answer, exit
    python -m app.agent --read-only .          # inspection only (no write/bash)

Requires ANTHROPIC_API_KEY in the environment (loaded via app config / .env).
"""

from __future__ import annotations

import argparse
import sys

from .agent import AgentConfig, CodingAgent, ToolCall, is_enabled


def _summarize_input(inp: dict) -> str:
    """A compact one-line view of a tool call's args for the trace."""
    for key in ("path", "command", "pattern"):
        if key in inp:
            val = str(inp[key]).replace("\n", " ")
            return val if len(val) <= 80 else val[:77] + "…"
    return ""


def _make_printer():
    """Stream the agent's progress to the terminal as it works."""
    def on_event(kind: str, payload: object) -> None:
        if kind == "tool":
            call: ToolCall = payload  # type: ignore[assignment]
            mark = "✗" if call.is_error else "→"
            detail = _summarize_input(call.input)
            print(f"  {mark} {call.name}({detail})", file=sys.stderr)
        elif kind == "text":
            # interim reasoning between tool calls
            text = str(payload).strip()
            if text:
                print(f"\n{text}\n", file=sys.stderr)
    return on_event


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.agent", description="Claude Code-style coding agent.")
    parser.add_argument("workdir", nargs="?", default=".", help="workspace directory (default: .)")
    parser.add_argument("-p", "--print", dest="prompt", help="run one prompt, print the answer, exit")
    parser.add_argument("--read-only", action="store_true", help="disable write_file/edit_file/run_bash")
    parser.add_argument("--no-bash", action="store_true", help="disable run_bash only")
    parser.add_argument("--model", help="override the model id")
    args = parser.parse_args(argv)

    if not is_enabled():
        print("coding agent is disabled — set ANTHROPIC_API_KEY (and CODING_AGENT_ENABLED=true).",
              file=sys.stderr)
        return 2

    config = AgentConfig(
        workdir=args.workdir,
        model=args.model,
        allow_write=not args.read_only,
        allow_bash=not (args.read_only or args.no_bash),
    )
    agent = CodingAgent(config)
    printer = _make_printer()

    # One-shot mode.
    if args.prompt:
        result = agent.run(args.prompt, on_event=printer)
        print(result.text)
        return 0

    # Interactive REPL.
    print(f"coding agent · workspace {agent.toolbox.root}"
          f"{' · read-only' if args.read_only else ''}", file=sys.stderr)
    print("type a request (Ctrl-D or 'exit' to quit)\n", file=sys.stderr)
    while True:
        try:
            line = input("» ").strip()
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            break
        if not line:
            continue
        if line in ("exit", "quit"):
            break
        try:
            result = agent.run(line, on_event=printer)
        except Exception as e:  # keep the REPL alive on a bad turn
            print(f"error: {e}", file=sys.stderr)
            continue
        print(f"\n{result.text}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
