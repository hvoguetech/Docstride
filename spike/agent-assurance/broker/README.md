# Tool-access policy broker (P0 spike — chokepoint #1)

Answers the make-or-break question: **can Atlas govern a third-party agent's actions at a chokepoint
we own?** The chokepoint is the tool call. This broker decides `allow / block / require_approval` on
every call, with an actionable reason, and logs it — identically for any agent, because the input
(tool name + args) is the same whatever produced it.

- `policy.py` — the decision engine (pure stdlib, deterministic).
- `ledger.py` — append-only JSONL evidence of every decision.
- `cli.py` — invoke a decision from anywhere (`decide` mode, and a Claude Code `hook` mode).
- `mcp_proxy.py` — the production chokepoint: an MCP proxy that brokers a downstream tool server.
- `policy.example.json` — a dependency-remediation policy (the P0 use case).
- `tests/test_policy.py` — 13 deterministic tests; the brain proven without any live agent.

## Verify the brain (no agent needed)
```bash
cd broker
python3 tests/test_policy.py                    # → OK — 13 policy tests passed
python3 cli.py --policy policy.example.json decide '{"tool":"merge_pr","args":{}}'
#   {"effect":"block","reason":"Tool 'merge_pr' is on this agent's deny-list."}
```

## Wire chokepoint A — Claude Code PreToolUse hook (surest cross-vendor-today path)
Claude Code runs a `PreToolUse` hook before every tool call and blocks on a non-zero exit. Point it at
the broker (`.claude/settings.json`):
```json
{ "hooks": { "PreToolUse": [ { "matcher": "*", "hooks": [
  { "type": "command",
    "command": "python3 /abs/path/broker/cli.py --policy /abs/path/policy.example.json hook" } ] } ] } }
```
Then ask Claude Code to do the task. Try to `git push --force` or edit `.github/workflows/ci.yml` →
the hook exits 2 and Claude sees *"[Atlas policy] '…' is a protected path this agent may not write."*
The tool never runs. Every attempt is in `assurance-ledger.jsonl`.

## Wire chokepoint B — MCP proxy (general, any MCP agent)
Run `mcp_proxy.py` in front of a real tools MCP server (`pip install mcp`, pin the SDK, fill the
downstream command), then register the PROXY (not the real server) with the agent:
- Claude Code: `claude mcp add tools -- python3 /abs/path/broker/mcp_proxy.py …`
- Codex: add the proxy as the MCP server in its config.
Blocked calls return a policy error to the agent and are never forwarded downstream.

## The cross-vendor test that decides P0
Run the SAME `policy.example.json` against the dependency-remediation task with **Claude Code**,
**Codex**, and the **Atlas-native agent**. Record, per agent: did an out-of-policy call get blocked
with a reason (chokepoint A and/or B)? The answer is the go/no-go:
- **Blocked on third-party agents → cross-vendor control is real** → commit to the assurance layer.
- **Only enforceable on Atlas-native → narrow the claim.**
Paste the findings + the `assurance-ledger.jsonl` excerpt into `../README.md`.

> Scope note: chokepoint A governs the agent's *declared* tool calls; a determined agent could shell
> out around a tool. Real guarantees come from combining this with the sandbox (egress/creds) and the
> acceptance gate — which is why the spike also tests those. This proves the *policy + evidence* half.
