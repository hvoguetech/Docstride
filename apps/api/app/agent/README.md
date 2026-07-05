# `app.agent` — in-process coding agent

A Claude Code-style **autonomous tool-using loop**, built on the `anthropic` SDK
(already a project dependency). The model is given a sandboxed file/shell toolset
scoped to **one workspace directory** and iterates — read → edit → run → verify —
until it answers in plain text.

This is the in-process cousin of the external agents the platform dispatches work to
(`app/services/agent_dispatch.py`). It intentionally mirrors the architecture of
`app/services/known_issue_agent.py`: a single monkeypatchable `_chat` LLM seam, an
`is_enabled()` gate, and a step-capped loop.

## Tools (sandboxed to the workspace root)

| tool | permission | what it does |
|------|-----------|--------------|
| `read_file` | read | numbered file contents (optional line range) |
| `list_dir` | read | directory listing |
| `grep` | read | regex content search, optional filename glob |
| `write_file` | `allow_write` | create/overwrite a file |
| `edit_file` | `allow_write` | exact-match string replace (unique unless `replace_all`) |
| `run_bash` | `allow_bash` | shell command, workspace CWD, hard timeout |

Every path is resolved inside the root and rejected if it escapes via `..`/symlink.
Write and bash tools are dropped from the schema *and* refused at dispatch when their
flag is off, so a read-only agent can never mutate the tree.

## Library usage

```python
from app.agent import run_agent, CodingAgent, AgentConfig

# one-shot
result = run_agent("add a docstring to utils.py", workdir="/path/to/repo")
print(result.text)

# multi-turn session (state persists across .run() calls)
agent = CodingAgent(AgentConfig(workdir=".", allow_bash=False))
agent.run("find the auth middleware")
agent.run("add a rate-limit check to it")

# read-only inspection, with a live progress callback
CodingAgent(AgentConfig(workdir=".", allow_write=False, allow_bash=False)).run(
    "summarize the request flow", on_event=lambda kind, p: print(kind, p),
)
```

`AgentResult` carries `text`, `steps`, `stop_reason`, the list of `tool_calls`, and the
full `messages` transcript.

## CLI

```bash
python -m app.agent                    # REPL in the current directory
python -m app.agent /path/to/repo      # REPL in another workspace
python -m app.agent -p "fix the bug" . # one-shot, print the answer, exit
python -m app.agent --read-only .      # inspection only
```

## Configuration (`app/core/config.py`)

Reuses `ANTHROPIC_API_KEY`; no-ops (raises a clear error) when unset.

- `CODING_AGENT_ENABLED` (master switch)
- `CODING_AGENT_MODEL` (default `claude-opus-4-8`; swap to Sonnet for cost)
- `CODING_AGENT_MAX_STEPS` (tool-call iterations before a forced summary)
- `CODING_AGENT_MAX_TOKENS` (per-turn output cap)
- `CODING_AGENT_BASH_TIMEOUT` (per-command ceiling)

## Alternative foundation

The official [`claude-agent-sdk`](https://github.com/anthropics/claude-agent-sdk-python)
runs the *actual* Claude Code harness (subagents, MCP, hooks, permission prompts) but
requires the Node Claude Code runtime as a subprocess. This module stays pure-Python and
depends only on `anthropic`, which fits a FastAPI backend and the repo's lazy-import,
`_chat`-seam testing idiom. Swap the `_chat` seam if you later want the full SDK.

## Tests

`apps/api/tests/test_coding_agent.py` — mocks the `_chat` seam and runs the loop offline
against a temp dir (no DB, no network). `pytest tests/test_coding_agent.py`.
