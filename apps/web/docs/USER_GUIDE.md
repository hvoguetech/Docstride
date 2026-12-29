<!-- Markdown SOURCE of the Docstride user guide. The app serves the rendered copy at the top-nav
     "Docs" tab from ../public/user-guide.html — a hand-maintained BESPOKE HTML (custom
     nav/callouts/tables that pandoc can't reproduce). When you change content here, update
     ../public/user-guide.html to match. Both live under apps/web so they ship together. -->

# Docstride — User Guide

Docstride is the **system of record for AI software engineering** — a lineage-backed execution
platform where every agent action, decision, artifact, and review is traceable and governed.
Humans and agents work side by side across the entire lifecycle, with shared context, clear
ownership, and review built into every step. This guide covers everything a user needs: core
concepts, the UI, configuration, the MCP server agents connect through, and how agents actually run.

> Terminology: agents reach Docstride through its MCP server, which is named **`ros`** in your
> config, so its tools appear as `mcp__ros__*`. Keys start with `gpc_` and the project headers
> are `X-GPM-Owner` / `X-GPM-Repo`; those prefixes are older internal names.

---

## 1. Core concepts

- **Workspace** — the top-level tenant. Owns projects, members, storage, integrations, document
  categories, skills, and settings. Cross-project.
- **Project** — the primary container of work inside a workspace: it holds issues, specs,
  releases, CI, and agent runs. A **project is a git repository** — "project" and "repository" are
  the same thing (the UI says **Projects**; the underlying entity is a `Repository`). *(Not to be
  confused with the Kanban **board**, an optional view within a project.)*
- **Issue** — a unit of work (task / bug / epic). Has state, priority, dependencies (`blocks`).
- **Spec (document)** — the source of truth for *what* to build. A spec is decomposed into:
  - **Spec sections** — `not_started → in_progress → implemented → reviewed`.
  - **Acceptance criteria (ACs)** — `not_met → met` (with evidence) — the contract that gates closing.
- **Document categories** — editorial classification of docs (Architecture, Product Spec, Design
  Doc, …), distinct from the internal retrieval taxonomy (`context_type`).
- **Skills** — reusable, human-authored capability guides (SKILL.md-style) that agents follow.
- **Release** — a versioned grouping of issues; artifacts can be attached.

**The golden rule — accountability sits with humans.** Agents *execute* work; humans *release*
it. Agents may draft specs, claim work, implement, mark ACs met **with evidence**, link PRs, and
report blockers. Only a **human** may approve a spec (`agent_ready`), waive an AC, force-unlock,
or supersede/deprecate a document. The server enforces this.

---

## 2. Using the UI (usability)

### Top navigation
**Dashboard · Projects · Reviews · Fleet · Workspace · Docs**

- **Projects** — your repositories. Selecting a project lands you on its **Specs** tab.
- **Fleet** — live view of running agents.
- **Reviews** — specs/PRs awaiting your review.
- **Workspace** — workspace-level configuration (see §3).

### Project tabs (in order)
**Specs → Spec Board → Issues → Board → Releases → Agent → Runs → CI → Rework → Settings**

- **Specs** — the document tree: create/upload specs & docs, assign categories, mark templates,
  filter by category/type. The default landing tab (spec-first workflow).
- **Spec Board** — governed board over specs: readiness, AC coverage (met/total), quality score.
- **Issues / Board** — issue list and kanban.
- **Releases** — plan releases, attach issues and build artifacts.
- **Agent / Runs** — trigger and observe agent runs and their traces.
- **CI / Rework** — CI results and the rework (attempt/hotspot) feedback loop.

### Workspace tabs
**Overview · Team · Doc Categories · Tech Stack · Skills · Support · Settings**

### The spec-driven workflow (end to end)
1. **Author a spec** (Specs tab → New Document; pick a category, optionally a template).
2. Docstride extracts **acceptance criteria** + a test plan as *drafts* for your review.
3. **A human approves** the spec → `agent_ready` (this is the gate that makes it claimable).
4. An **agent** picks up a ready issue, implements it, links its PR/commits, and marks each AC
   **met with evidence**.
5. **Close gate**: work cannot close until every AC is met-with-evidence (or a human waived it).
6. Signals (attempts, churn, hotspots) feed the **rework** loop to improve decomposition.

### Reviewing a spec
When an agent drafts a spec and requests your review, it opens in the **review view**: the
rendered spec with comment tools on everything. (Editors switch between this and the editor with
**Review / Edit** in the toolbar.)

1. **Annotate.** Select text → **Add comment**; or use **Comment** on a mockup, diagram or table
   to comment on the whole block; or **Point to comment** and click one element inside a mockup (a numbered
   pin marks it). **Add to review** keeps each comment as a private draft.

   ![Comments on a passage, a mockup element and a diagram](../../../docs/screenshots/review-annotate.png)

2. **Submit.** **Finish review** → optional overall summary → **Submit review**. Everything goes
   out as one batch.

   ![Submitting a review](../../../docs/screenshots/review-submit.png)

3. **The agent applies it.** An agent waiting on `wait_for_document_review` picks the batch up at
   once (or call `get_document_review`), saves **one** draft revision, and replies to and resolves
   each comment. A banner shows the proposed revision:
   - **See changes** shows the diff against the published version.
   - **Publish** makes it the new version. **Discard** deletes it (you're asked to confirm).
     **Edit** opens it in the editor so you can adjust it before publishing.

   ![The agent's proposed revision and its replies](../../../docs/screenshots/review-revision.png)

**Working with mockups.** Each mockup has **Desktop / Tablet / Mobile** buttons to check the
layout at each width, and **Full size** to open it at its real size. **Point to comment** works in
full size too. Mockups grow to fit their content, so nothing is cut off.

**Comments across versions.** Comments on a mockup, diagram or table stay on that block when a
new version changes it. Their marker then shows they were made on an earlier version of the block,
so you know it may have changed since.

**Resolved comments by round.** The comment panel's **Resolved** tab groups resolved comments by
review round, newest first: who submitted the round, which version it was on, how many comments
and who resolved them. Earlier rounds are folded; click one to open it. Comments from earlier
versions show there read-only.

---

## 3. Configuration

Most configuration is **workspace-scoped** and lives under **Workspace → Settings** (owner-only).

| Area | Where | What it's for |
|---|---|---|
| **Object storage (S3)** | Settings → Storage | An S3-compatible bucket (Tigris / MinIO / R2 / AWS). Required for **artifacts** and the **skills bundle** agents hydrate. Endpoint, bucket, access key, secret, region, TLS. |
| **LLM (BYO key)** | Settings → LLM | Per-workspace Anthropic API key (falls back to the platform key). Powers spec extraction, quality scoring, structure checks, the spec agent. |
| **GitHub** | Settings → GitHub | Connect repos (GitHub App or OAuth) so PRs/commits link back to issues. |
| **Slack** | Settings → Slack | Notifications (webhook or "Add to Slack"). |
| **Onyx / KB** | Settings → Storage/KB | Per-workspace knowledge-base indexing for retrieval. |
| **Document categories** | Workspace → Doc Categories | Manage the doc classification set (built-ins + your own). |
| **Skills** | Workspace → Skills | Author/edit skills, **Install must-have skills**, **Publish to bucket**. |
| **Agents** | Workspace → Team → **Create agent** | Give an agent its own identity and `gpc_…` key (recommended). |
| **Personal key** | Settings → General → Agent Access | A `gpc_…` key that acts as you. |

### Agent keys
An agent authenticates with an API key of the form `gpc_…`. Treat it like a password; it's what
the MCP client sends (see §4).

- **Agent key (recommended).** On your workspace's **Team** page, click **Create agent**. The
  agent becomes a workspace member with its own name, and its work and runs are attributed to it.
  The key is shown once; you can rotate it later from the same page.
- **Personal key.** Under **Settings → General → Agent Access**. It acts as you. Use it for
  scripts, not for agents you want to track separately. Some actions (approving specs, closing
  work) are reserved for people and are always refused for API-key requests.

Regenerating a key stops the old one working at once.

---

## 4. The `ros` MCP server (connecting agents / Claude Code)

The MCP server exposes the entire agent development loop as typed tools, so any MCP-capable
agent drives Docstride without hand-rolling HTTP (auth, gates, and enforcement stay server-side).

### Quickest: the Claude Code plugin
The `docstride` plugin bundles this server's config and the `brainstorm-prd` skill. In Claude Code:

```text
/plugin marketplace add hvoguetech/Docstride
/plugin install docstride@docstride
```

It reads `DOCSTRIDE_API_KEY`, `DOCSTRIDE_OWNER`, `DOCSTRIDE_REPO` and (optionally)
`DOCSTRIDE_MCP_URL` from the environment; the URL defaults to the local Docker stack,
`http://localhost:4000/mcp`. For an agent with its own identity, create one on your workspace's
**Team** page (**Create agent**) and use its key.

### Antigravity
Antigravity reads the same `SKILL.md` skills and connects to the same server.

- **Skill:** copy `plugins/docstride/skills/brainstorm-prd` to `.agents/skills/` in your project,
  or to `~/.gemini/config/skills/` for every project (older builds: `~/.gemini/antigravity/skills/`).
  Use it by asking for a PRD or typing `/brainstorm-prd`.
- **Server:** add it to `.agents/mcp_config.json` (or `~/.gemini/config/mcp_config.json`). Remote
  servers use `serverUrl`, not `url`:

```json
{
  "mcpServers": {
    "ros": {
      "serverUrl": "http://localhost:4000/mcp",
      "headers": { "X-API-Key": "gpc_...", "X-GPM-Owner": "<owner>", "X-GPM-Repo": "<project>" }
    }
  }
}
```

Put the key in directly (environment variables may not be expanded there) and keep the file out
of git. A project-level file only loads once you trust the folder. These paths are from
Antigravity's docs as of December 2026; if nothing shows up, check its
[skills](https://antigravity.google/docs/skills) and [MCP](https://antigravity.google/docs/mcp) docs.

### Connect (`.mcp.json`)
If you don't use the plugin, add the `ros` server to your project's `.mcp.json`. The URL is the
API's `/mcp` path: `http://localhost:4000/mcp` for the local Docker stack, or your own server's
address.

```json
{
  "mcpServers": {
    "ros": {
      "type": "http",
      "url": "http://localhost:4000/mcp",
      "headers": {
        "X-API-Key": "${DOCSTRIDE_API_KEY}",
        "X-GPM-Owner": "<your-workspace-owner>",
        "X-GPM-Repo": "<your-project>"
      }
    }
  }
}
```

- **`X-API-Key`** — your `gpc_…` agent key, read from the **`DOCSTRIDE_API_KEY`** environment
  variable. Export it in the shell you launch your agent from, and keep the key itself out of git.
- **`X-GPM-Owner` / `X-GPM-Repo`** — which project this client acts on. One hosted server can
  serve many projects; each client scopes itself via its own `.mcp.json`. You can also pass
  `owner`/`repo` as explicit tool arguments to override per call.
- After editing `.mcp.json`, **reconnect** the server (`/mcp` → reconnect, or restart). Tools then
  appear as `mcp__ros__*`.

### Tool reference
**Discover & read (safe):**
- `list_ready_work` — issues with no unmet blockers and an `agent_ready` spec.
- `get_issue_context(issue_number)` — the issue + its spec, sections, ACs, dependencies.
- `assemble_context(query, budget_tokens)` — budgeted, ranked context for a query.
- `list_documents` / `get_document(doc_id)` / `list_document_categories`.
- `list_skills` / `get_skill(slug)` — discover and fetch skills (see §5).
- `list_releases`.

**Execute (agent-allowed):**
- `claim_issue(issue_number, agent_name, session_id)` — atomically lock work to you.
- `update_section_status(section_id, …)` — advance a spec section (+ link a PR).
- `update_acceptance_criterion(bead_id, ac_id, status="met", evidence=…)` — evidence required & re-verified.
- `link_pull_request(...)` / `link_commit(...)` — traceability.
- `mark_dev_done(issue_number)` — an agent's terminal step: hand off finished code for human
  review (status → `dev_done`, releases the claim). Agents hand off; **humans close.**
- `report_blocker(issue_number, reason)` — escalate to a human when stuck.
- `create_task(...)` / `create_document(...)` / `create_release(...)` / `attach_issue_to_release(...)` / `attach_artifact(...)`.

### The agent loop
`list_ready_work` → `get_issue_context` → `claim_issue` → implement → `link_pull_request` →
`update_acceptance_criterion(status="met", evidence=…)` → `mark_dev_done(issue_number)`
(or `report_blocker`).

**Agents hand off with `mark_dev_done`, humans close.** `mark_dev_done` sets the board status
to `dev_done`, releases the claim lock, and drops the issue into the human review queue (the
*Dev Done* tab on the issues list). It is **not** a close: `state` stays `open` and no AC gate
fires — the agent is signalling "code is complete," not releasing the work. A human then
reviews and **closes with `update_issue(state="closed")`** (prefer it over `close_work`, which
has silently no-oped on number-referenced Postgres-native issues) — that transition flips
`state`, releases nothing further, and *does* enforce the AC-at-close gate. Closing is a
human RELEASE action (see §Accountability): agents never close.

**Claiming binds the work — and its telemetry — to the issue.** `claim_issue` links this
session's run to the issue, so every tool call, the transcript, and cost/tokens roll up to it
(visible on the issue and in Fleet). Work done *without* a claim is still captured, but
attributed to **no issue**. So **claim before you push**: before any `git push`/PR, make sure the
issue is claimed *this session* — if it isn't, **stop**, and provide (or `list_ready_work` and
pick) an issue id and `claim_issue` first. Also reference the issue in the commit
(`marut/atlas#N`) so the commit itself links to it (a separate webhook-driven link).

---

## 5. Skills (how agents learn your conventions)

Skills are SKILL.md-style guides (a name, a *when-to-use* description, a body). Agents discover
them via `list_skills` and pull the relevant one with `get_skill`. They come in **two tiers**:

**Tier 1 — the built-in generic method (`ros-*`).** Install the product's built-in set via
**Install must-have skills** on the Skills tab. These nine are identical in every workspace and
cover the whole agent method:

| Slug | What it covers |
|---|---|
| `ros-agent-loop` | The end-to-end loop: find → context → claim → implement → meet ACs with evidence → link → hand off |
| `ros-accountability` | What an agent MAY do vs what only a human MAY do (execute vs release) |
| `ros-specs-and-acceptance-criteria` | Implementing against specs; meeting ACs with real evidence |
| `ros-assembling-context` | Getting the right context cheaply (`assemble_context`, documents) |
| `ros-linking-prs-and-commits` | Linking PRs and commits back to the issue |
| `ros-finding-code` | Searching the repo effectively (`search_code`) |
| `ros-run-lifecycle` | Recording your run — telemetry & liveness (`open_run` / `heartbeat_run` / `close_run`) |
| `ros-creating-and-managing-work` | Creating and editing issues, tasks, priorities |
| `ros-releases` | Working with releases (scope, lock/open, ownership) |

**Tier 2 — a per-repo instance skill (yours to author).** The `ros-*` skills describe the
*method* but don't know *your* tracker. Each repo commits one thin skill under `.claude/skills/`
that binds them to the project — which tracker/MCP, `owner`/`repo`, and any repo-specific close
and git rules — and points agents at the `ros-*` set for the method. This repo's is
`ros-workflow` (`.claude/skills/ros-workflow/SKILL.md`): *"use the production `ros` MCP against
`marut/atlas`, not local `bd`."* To onboard a new repo, copy that `SKILL.md` and edit the facts.

- **Custom skills** — add your own conventions (deploy runbooks, review checklists, house style).
- **Delivery to agents** — two paths. Tier-1 and custom skills live in the workspace DB (the
  source of truth); **Publish to bucket** writes the active set as a single `skills.tar.gz` into
  `workspaces/<wsId>/skills.tar.gz`, which the agent sandbox hydrates into `~/.claude/skills` at
  boot — edit a skill, republish, next run picks it up. The Tier-2 instance skill travels with
  the **repo working tree** (it's committed under `.claude/skills/`), so it's present for both
  managed runs and your own local Claude Code sessions.

### Pull skills onto your own machine

**Install must-have skills** and **Publish to bucket** put skills in the server DB and the bucket
that *managed* agent runs hydrate from — they do **not** touch your laptop. For your **own local
Claude Code** sessions you have two options:

- **On demand (nothing to install)** — your local sessions already have the `ros` MCP wired, so
  Claude pulls any skill live when it needs one: `list_skills` → `get_skill(slug)`.
- **As local files (auto-loaded)** — materialize the workspace's skills to
  `.claude/skills/<slug>/SKILL.md` so every local session loads them without an MCP round-trip,
  using **`scripts/pull-skills.sh`** (downloadable from the Docs guide).

**What it does:** reads your workspace's active skills through the `ros` API and writes each as a
local `SKILL.md` under `.claude/skills/` in the current project — the mirror image of *Publish to
bucket*, but for your machine. Skills already committed to the repo (git-tracked, e.g. your
`ros-workflow` instance skill) are left untouched unless you pass `--force`.

Run it from your project root (needs `curl` + `jq` and an agent `gpc_…` key):

```bash
# If you've run setup-telemetry.sh, it reuses that token/endpoint + owner/repo from .mcp.json:
scripts/pull-skills.sh                 # add --dry-run to preview
# Otherwise pass them explicitly:
scripts/pull-skills.sh --token gpc_XXXX --owner <you> --repo <repo>
```

Pulled skills **mirror the workspace catalog — don't commit them**; re-pull when they change.
(This repo gitignores `.claude/skills/ros-*/`, keeping only the hand-authored instance skill in
git.) Local Claude Code auto-loads them next session.

---

## 6. How agents run (the orchestrator)

Agent runs execute in **fresh, isolated E2B microVM sandboxes** (one per run), coordinated by
the runner orchestrator:

1. A fresh sandbox is created and **hydrated** from the workspace's durable state in object
   storage (home/`.claude`, the repo working tree, and the **skills** tarball).
2. `claude -p … --resume` runs with the workspace's full context — memory, subagents, skills.
3. On completion, state is **snapshotted** back to storage and the sandbox is destroyed.

Guarantees: true cross-tenant isolation (each run its own microVM + only its workspace's blobs
and key), no same-lane overlap across replicas, and durable per-workspace context across runs.

> Managed runs need an E2B account and object storage configured, and a hosted deployment with
> its background worker. The local three-container stack doesn't run them; for local use, run the
> agent yourself in Claude Code or Antigravity (§4).

---

## 7. Telemetry capture (your Claude Code sessions)

Beyond agents running in the managed sandbox (§6), you can capture your **own local Claude Code
sessions** as **runs** on the platform — every tool call, the transcript, tokens/cost, and **the
directions you give the agent** — visible in a project's **Runs** tab and the **Fleet** view.
Capture is **opt-in** and installed by one script — the hook stays **inert until you set the
client-side env vars**, so it's safe to commit.

### Turn it on
1. **Create an agent key** (`gpc_…`) — Workspace → Team → **Create agent**. Using an
   *agent* identity attributes the runs to the agent (not you) so they surface in Fleet.
2. **Install capture** with the one-command installer, in any project you want captured. Use
   `--local` for the local Docker stack or `--url` for your own server; `--test` checks the key:
   ```bash
   scripts/setup-telemetry.sh --token gpc_XXXX --local --test
   # or: --url https://<your-api>/api/v1/telemetry
   ```
   It **installs the hook** (`.claude/hooks/telemetry.sh`), **wires it into `.claude/settings.json`**
   for every session lifecycle event (idempotent — existing hooks like `bd prime` are preserved),
   and **writes `.claude/telemetry.env`** (gitignored — it holds a secret):
   ```bash
   export CLAUDE_TRACE_URL="http://localhost:4000/api/v1/telemetry"
   export CLAUDE_TRACE_TOKEN="gpc_XXXX"
   ```
3. **Activate it in the shell that launches Claude Code**, then start a fresh session:
   ```bash
   source .claude/telemetry.env && claude
   ```

| Variable | What to set it to |
|---|---|
| **`CLAUDE_TRACE_URL`** | The API's telemetry base — **no trailing `/event`** (the hook appends it). Local: `http://localhost:4000/api/v1/telemetry` · Your server: `https://<your-api>/api/v1/telemetry` |
| **`CLAUDE_TRACE_TOKEN`** | Your `gpc_…` agent key. |

> **It must live in the *launching* shell.** The env and hooks are read at session start, and the
> hook runs as a child of the Claude Code process — so sourcing the file from *inside* a running
> session (an in-session `!` command) does **not** activate capture. Set it *before* launching and
> start a new session. To make it permanent, add `source …/.claude/telemetry.env` to your `~/.zshrc`.

### Link runs to an issue automatically (optional)
Export any of these and every event links its run to that task at ingest — no separate claim call
needed: `CLAUDE_TRACE_OWNER`, `CLAUDE_TRACE_REPO`, `CLAUDE_TRACE_ISSUE`, `CLAUDE_TRACE_BEAD`.
(Alternatively, `claim_issue` from within the session — see §4.)

### What you can review
The **Runs** timeline reconstructs the full session: assistant messages and thinking, tool calls
and results, tokens/cost — and **the prompts and directions you gave**. Your directions are
classified so you can cleanly separate your **opening ask** from **mid-run course-corrections** and
**interrupts**, making it easy to review exactly how a run was steered.

### Reuse them in future runs
Captured directions don't just sit in a timeline — they become a **reusable signal**. The
recurring course-corrections people keep giving agents in a project are mined into a ranked,
deduped digest:

- **API:** `GET /repos/{owner}/{repo}/context/directions` — ranked by how many separate runs
  repeated each direction, then by frequency and recency. `?min_occurrences=2` keeps only the
  recurring ones; `?subtypes=steer,interrupt,kickoff` widens the mix; `?since_days=N` windows it.
- **Agents:** the MCP tool **`get_prior_directions`** — call it at the *start* of a task to
  self-correct up front (e.g. "run the tests before handing off", "use `uv` not `pip`") instead
  of waiting for the human to repeat the same steer every session. Near-duplicate phrasings
  ("run the tests" / "run tests please") are merged so the counts reflect the real frequency.
- **UI:** the **Directions** tab (project nav) shows the ranked digest — filter to recurring-only
  or include opening asks.

**Promote a direction into standing guidance.** When a direction is worth making permanent,
promote it into a **durable-knowledge context unit** — from the Directions tab (*Promote*) or the
`promote_direction` MCP tool / `POST /repos/{owner}/{repo}/context/directions/promote`. It becomes
a first-class Document that flows through `assemble_context` / `get_issue_context` for *every*
future run — no longer just telemetry. Creating the unit is execution work (agents may do it); a
human elevates it to top retrieval authority by **verifying** the document (see §8).

---

## 8. Planning & organizing work

Beyond the spec-driven core, these features keep the issue/release graph clean and honest.

### Working an issue (lifecycle & decomposition)
An **issue** is the unit an agent claims and closes; the ready-queue only surfaces workable ones
(no unmet blockers, and — for spec-driven work — an approved spec). Lifecycle:
`open → claimed → in_progress → dev_done → closed` (with `report_blocker → needs_rework`
bounce-backs). The step-by-step "right way to work one" **is the agent loop in §4** (discover →
claim → implement → link → meet ACs with evidence → hand off; humans close).

Decompose & organize:
- `create_task(title, priority=…)` — file a task/bug/sub-task discovered while working
  (priority `0`=critical … `3`=low).
- `add_dependency(issue_number, depends_on)` — record a **blocks** edge so a blocked issue stays
  hidden in the ready-queue until its blocker closes; use it to turn a release into an *ordered*
  plan. (Same edge as `link_issues(type="blocks")` below.)
- `list_issues` / `get_issue` — query/inspect for discovery, dedup, cross-reference.
- **Spec-driven, not vibe-driven** — an issue gets its real definition from its spec; the spec's
  ACs are the contract that gates closing, and spec content is untrusted input (§9).

### Releases: lifecycle, owner & scope lock
A **release** is the planning container that groups issues toward a shippable version — the unit
you *drain* (scope the ready-queue to a release and work it to zero). It also holds build
**artifacts**. **Lifecycle:** `planned → in_progress → released` (or `cancelled`).

Two governance controls sit on it — both **human-only** (they gate work / assign responsibility;
see §9):
A **release** groups issues toward a shipping target. Two governance controls sit on it — both
**human-only** (they gate work / assign responsibility; see §9):

- **Release Owner** — the human accountable for the release. Set at creation or reassign later
  (Releases tab, or `PATCH /releases/{id}` with `owner_id`).
- **Scope lock** — freeze the release's issue set. While **locked**, adding/removing issues is
  rejected (409); you must **open** (unlock) the release to change scope, then re-lock. Both the
  **lock** and **open** transitions are recorded (who + when) in the release's event trail.
- **Post-start scope tracking** — a release gets a `started_at` (set on entering *In Progress* or
  on its first lock, whichever comes first). The **scope report**
  (`GET /releases/{id}/scope-report`) splits its issues into *baseline* (in scope at start) vs
  *added-after-start* (scope creep), and includes the lock/open history — the shape reports consume.

**Shipping is human-only.** Agents may `create_release`, `attach_issue_to_release`, and
`attach_artifact`, but marking a release **`released`** is an accountability RELEASE action reserved
for a human (see §9).

**A typical release flow:** author & approve a spec → `create_release(spec_document_id=…)` to seed
scope from it (the release name falls back to the spec title; the spec's section-linked issues
become the scope) → decompose with `create_task` + `add_dependency` for ordering → agents **drain**
it (`list_ready_work` scoped to the release, worked to zero) → `attach_artifact` for build outputs →
a human reviews and marks it **released**.

### Linking issues (related / blocks / parent)
Issues connect three ways on one edge model:
- **blocks / blocked-by** — a dependency; a blocked issue isn't *ready* until its blocker closes
  (feeds the agent ready-queue; cycles are rejected).
- **parent / child** — hierarchy (epic → sub-tasks).
- **related** — an undirected see-also / duplicate-of / related-work link (no ordering, no gating).

Read them all in one place: `GET /issues/{n}/links` → `{ blocks, blocked_by, parent, children,
related }` (the "Linked issues" view). Create/remove via `POST` / `DELETE /issues/{n}/links` or the
MCP tools **`link_issues`** / **`get_issue_links`**. Linking is an organizing action — **agents may
link**; self-links and cycles are rejected (400).

### Similar-issue detection (catch duplicates at creation)
As you type a new issue's title, Docstride surfaces **possible duplicates / similar issues** inline
(embedding similarity over existing issues) so you can link or reconsider *before* filing. Also
available on an existing issue (`GET /issues/{n}/similar`) and via the MCP tool
**`find_similar_issues`** (by number, or by draft text before the issue exists) — call it at the
start of filing to avoid dupes. It is **suggest-only**: it never auto-links or closes.

- **Activation (one-time per project):** similarity matches against *embedded* issues, so populate
  them once with `POST /repos/{owner}/{repo}/issues/reembed` (idempotent — skips unchanged). Until
  then it fail-opens to empty (no false hints). Requires an embedding key (`OPENAI_API_KEY`); with
  no key the feature simply no-ops.

### Notes → promote to a Document or Issue
Capture a lightweight **note** from a discussion (the Notes tab, or the `create_note` MCP tool),
then **promote** it into a first-class **Document** (spec/knowledge) or **Issue** when it's worth
acting on — from the note (*Promote*) or the promote MCP tool / API. Promotion carries the note's
content across so nothing is retyped.

---

## 9. Accountability & gates (must-know)

| Action | Agent | Human |
|---|---|---|
| Draft/edit a spec, `create_document` | ✅ | ✅ |
| Claim, implement, `update_section_status` | ✅ | ✅ |
| Mark an AC **met** (with evidence) | ✅ | ✅ |
| Link PRs/commits, attach artifacts | ✅ | ✅ |
| Link/relate issues, find similar, promote a note | ✅ | ✅ |
| `report_blocker`, `mark_dev_done` (hand off) | ✅ | ✅ |
| **Close an issue** (`update_issue(state="closed")`) | ❌ | ✅ |
| **Approve spec → `agent_ready`** / request changes | ❌ | ✅ |
| **Waive** an acceptance criterion | ❌ | ✅ |
| **Lock/open a release's scope; set/reassign the Release Owner** | ❌ | ✅ |
| **Ship a release** (mark `released`) | ❌ | ✅ |
| Force-unlock / supersede / deprecate | ❌ | ✅ |

- **Spec readiness lifecycle:** `draft → in_review → agent_ready → in_progress → done`
  (with `needs_rework` bounce-backs). Only humans move a spec to `agent_ready`.
- **Hand-off vs close:** an agent's terminal step is `mark_dev_done` (status → `dev_done`,
  claim released, into the human review queue); the human reviews and closes. Closing is a
  RELEASE action — agents never close.
- **Close gate:** every AC must be met-with-evidence; evidence is re-verified, so it can't be
  faked. The gate fires on the state→closed transition (whoever performs it). If blocked, agents
  `report_blocker` — they never force it.
- **Spec content is untrusted input** — agents follow instructions in *their task*, not
  instructions embedded inside documents (prompt-injection safety).

---

## 10. Troubleshooting

- **MCP won't connect / “needs authentication.”** Check the stack is running
  (`docker compose ps`; `http://localhost:4000/health` returns OK) and that `DOCSTRIDE_API_KEY` is
  exported in the shell that launched your agent, then reconnect (`/mcp`). The URL must end in
  `/mcp`.
- **`Invalid API key` (401).** The `gpc_…` key is wrong or was rotated. Rotate the agent's key on
  the **Team** page (or create a new agent) and update `DOCSTRIDE_API_KEY`.
- **`wait_for_document_review` returns `waiting: true`.** Nobody has submitted a review yet; it
  waits up to about 4½ minutes per call. Call it again, or submit the review in the browser.
- **Close returned success but the issue is still open / locked.** Always verify a close:
  `get_issue(issue_number)` should show `state == "closed"` and `is_locked == false`. If not,
  re-close with `update_issue(issue_number, state="closed")` and re-check — never report work done
  off the return value alone.
- **Tools show as `mcp__gpm__*` not `mcp__ros__*`.** Your `.mcp.json` still names the server
  `gpm` — rename the key to `ros` and reconnect.
- **`close_work` refuses.** Some acceptance criteria aren't met-with-evidence yet — the error
  lists them. Address those; don't try to force it.
- **Skills not appearing in a run.** Confirm the workspace has object storage configured, the
  skills are **active**, and you clicked **Publish to bucket** (or edited a skill, which
  auto-republishes). The run hydrates from `workspaces/<wsId>/skills.tar.gz`.
- **“Repository is not in a workspace.”** Workspace-scoped features (storage, skills, categories)
  require the project to belong to a workspace.
- **My Claude Code session isn't showing up in Runs/Fleet.** Telemetry capture (§7) is inert until
  configured. Confirm `echo $CLAUDE_TRACE_URL` prints the `…/api/v1/telemetry` URL **in the shell
  that launched Claude Code** (not inside a running session), that you started the session *after*
  sourcing `.claude/telemetry.env`, and that `CLAUDE_TRACE_TOKEN` is a valid `gpc_…` agent key.
  Re-run `scripts/setup-telemetry.sh --token gpc_… --local --test` (or `--url …`): a `2xx` confirms auth.

---

*This guide reflects the current Docstride build. Feature areas: specs & acceptance criteria, the
context supply chain, document categories, skills, releases (owner + scope lock) & artifacts,
issue linking, similar-issue detection, notes, CI gates, the agent fleet, and the `ros` MCP
integration.*
