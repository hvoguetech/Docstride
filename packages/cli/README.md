# ros-cli

Install a repo's **centrally-managed Claude Code skills** — and, optionally, the
**telemetry hooks** — into a local `.claude/`. Skills are pulled **live from the platform's
skills API** (the same repo-scoped endpoints the `ros` MCP/agents use), so a teammate or a
fresh agent sandbox gets the workspace's *current* skills with one command. The installed
command is `ros`.

> **Not published to npm yet.** Until it is, run it from a checkout or a **downloaded zip** with
> `npx .` (see [Download & run](#download--run-offline-zip)). The `npx ros-cli …` forms below apply
> once published — confirm the name is free first, or use a scope like `@your-org/ros`.

Two modes: **online** (default — always current) or **offline** (from a snapshot baked into
the package by `ros bundle`, so a downloaded folder installs with no network).

## Usage

```bash
npx ros-cli init   [owner/repo] [options]    # install skills + hooks into .claude/
npx ros-cli bundle [owner/repo] [options]    # snapshot the repo's skills into the package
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
| `--offline` | (`init`) Install skills from the bundled snapshot instead of the API |
| `--from <dir>` | (`bundle`) Snapshot skills from a local `<slug>/SKILL.md` dir — no key/network |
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

# Fully offline — install from the snapshot baked into this folder (no network, no key)
npx ros-cli init --offline
```

## Offline bundle

`ros bundle` fetches the repo's live skills and writes them into the package's own
`assets/skills/<slug>/SKILL.md` (plus an `assets/skills/bundle.json` manifest). Commit that —
or publish the package — and the folder becomes **self-contained**: `ros init --offline` then
installs those skills with no network and no key. Re-run `ros bundle` to refresh the snapshot
(it fully replaces the previous one, so skills removed upstream drop out). Hooks are always
bundled, so they install offline regardless.

```bash
npx ros-cli bundle marut/atlas --key gpc_…       # refresh the baked-in snapshot (live API)
npx ros-cli bundle --from ./.claude/skills       # …or from a local dir — no key, no network
npx ros-cli init --offline                       # install it anywhere, no network
```

## Download & run (offline zip)

For a teammate or a fresh machine — no key, no network, no `npm install`: hand them a **zip** of this
package (skills already baked into `assets/skills/`) and they run it with `npx .` from the unzipped
folder. The package is dependency-free, so `npx .` runs instantly.

Build the zip (skills come from whatever is currently baked in — refresh first with
`ros bundle …` or `ros bundle --from <dir>`):

```bash
npm run dist        # → dist/ros-skills.zip  (also copies to apps/web/public/ros-skills.zip if present)
```

Recipient:

```bash
unzip ros-skills.zip -d ros
cd ros
npx . init --offline --global      # → ~/.claude  (omit --global for ./.claude, or --dir <path>)
```

The web app serves the built zip at `/ros-skills.zip`, linked from the user guide (Skills → *download
& npx*), so onboarding is a one-click download.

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
