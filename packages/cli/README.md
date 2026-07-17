# ros-cli

Install a repo's **centrally-managed Claude Code skills** — and, optionally, the
**telemetry hooks** — into a local `.claude/`. Skills are pulled **live from the platform's
skills API** (the same repo-scoped endpoints the `ros` MCP/agents use), so a teammate or a
fresh agent sandbox gets the workspace's *current* skills with one command. The installed
command is `ros`.

> Confirm `ros-cli` is available on npm before `npm publish` (or set your own scope, e.g.
> `@your-org/ros`).

## Usage

```bash
npx ros-cli init [owner/repo] [options]
```

`owner/repo`, the API key, and the API base are resolved in this order:

- **owner/repo** — the `owner/repo` argument → `--owner`/`--repo` → a nearby `.mcp.json`
  (`mcpServers.ros.headers.X-GPM-Owner` / `X-GPM-Repo`).
- **key** — `--key` → `$ROS_API_KEY` → `$CLAUDE_TRACE_TOKEN` → `.mcp.json`
  (`mcpServers.ros.headers.X-API-Key`). Use an **agent key** (`gpc_…`); reads only need
  repo access.
- **api base** — `--api` → `$ROS_API_URL` → the platform default.

### Options

| Flag | Effect |
|------|--------|
| `--api <url>` | API base URL |
| `--key <gpc_…>` | Agent API key |
| `--owner` / `--repo` | Repo, if not given as `owner/repo` |
| `--global` | Install into `~/.claude` instead of `./.claude` |
| `--dir <path>` | Install into `<path>/.claude` |
| `--skills-only` | Skills only (skip hooks) |
| `--hooks-only` | Hooks only (skip skills) |
| `--yes`, `-y` | Assume "yes" to the hooks consent prompt (required when non-interactive) |
| `--dry-run` | Show what would happen; write nothing |

### Examples

```bash
# Skills + hooks into ./.claude, prompting for hook consent
npx ros-cli init marut/atlas --key gpc_…

# Skills only; owner/repo/key read from ./.mcp.json
npx ros-cli init --skills-only

# Everything into ~/.claude, no prompts (CI/onboarding scripts)
npx ros-cli init marut/atlas --global --yes
```

## What it writes

- **Skills** → `<claude>/skills/<slug>/SKILL.md`, rendered byte-for-byte the way the platform
  materializes skills (YAML frontmatter `name`/`description` + markdown body). Re-runs sync:
  files are reported as `created` / `updated` / `unchanged`.
- **Hooks** → copies the (inert) `hooks/telemetry.sh` + `telemetry.env.example`, then merges
  telemetry entries into `<claude>/settings.json` for `SessionStart`, `UserPromptSubmit`,
  `PostToolUse`, `Stop`, `SubagentStop`, `SessionEnd`. The merge is **idempotent** (keyed on
  the command path) and **non-destructive** (existing hooks/keys are preserved). The command
  is written as an absolute path so it resolves for both project- and `--global` installs.

## Trust & telemetry

Hooks run a command on every session/tool event, so hook installation is **consent-gated**
(and refused in non-interactive shells unless you pass `--yes`). The bundled `telemetry.sh`
is **inert by default** — it captures nothing until `CLAUDE_TRACE_URL` is set. To turn capture
on, fill in the token and source the env:

```bash
cp .claude/telemetry.env.example .claude/telemetry.env   # set CLAUDE_TRACE_URL + CLAUDE_TRACE_TOKEN
source .claude/telemetry.env
```

Skills are inert markdown and are installed without a prompt.
