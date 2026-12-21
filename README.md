# Docstride

**Write PRDs your agents can actually build from.**

You brainstorm the PRD with Claude Code, from your own notes. You review it in Docstride the way
you'd review a design: annotate passages, mockups and diagrams, and submit all of it at once.
Claude Code picks the review up as soon as you submit, applies everything in one revision and
answers each comment. When you approve the spec, it becomes the locked brief the agent builds
against.

![Reviewing a PRD in Docstride: comments on a passage and on a mockup element](docs/screenshots/review-annotate.png)

## Why

Writing the markdown is the easy part; any agent can do that. What's hard is the conversation
around it:

- **Feedback in chat gets lost.** You say "make the empty state friendlier" in one message and
  "drop the second step" three messages later. The agent revises from memory, and nobody can see
  what was asked, what changed or why.
- **You think visually; chat doesn't.** A PRD is easier to judge as a screen, a flow or a data
  model than as paragraphs. You want to point at the button and say "not here".
- **The spec drifts from the work.** Once building starts, the tasks live somewhere that knows
  nothing about the spec they came from.

Docstride is where the PRD lives while you and your agent work on it:

- **Your agent stays where it is.** Claude Code (or any MCP client) reads your Obsidian vault,
  your repo and your docs, drafts the PRD and publishes it. Docstride doesn't import your notes.
- **Review in one pass.** Highlight passages, comment on a mockup, diagram or table, or point at
  one element inside a mockup. Your comments stay private drafts until you press *Submit review*.
- **The review goes straight back to the agent.** It's waiting for your submission, applies the
  whole batch as one revision you can diff, replies to each comment and resolves it.
- **People hold the gates.** Agents draft, revise, plan and build. Only people approve the spec,
  accept the plan and close the work, and the API enforces this for agent keys.

## How it works

```
  Your context (Obsidian, code, docs)
        │
        ▼
  ┌──────────────┐  publish draft   ┌─────────────────────────────────┐
  │ Claude Code  │ ───────────────▶ │ Docstride                       │
  │ brainstorm + │                  │ annotate text, mockups and      │
  │ draft PRD    │ ◀─────────────── │ diagrams → submit review        │
  └──────────────┘  review arrives  └─────────────────────────────────┘
        │  one revision; reply to and resolve each comment
        ▼
  You approve the spec ─▶ agent plans ─▶ you accept the plan ─▶ agent builds ─▶ you close
```

1. **Brainstorm.** Ask Claude Code for a PRD. The `brainstorm-prd` skill asks you questions,
   reads the notes you point it to, drafts the PRD with acceptance criteria, mockups and
   diagrams, and publishes it with its sources listed.
2. **Review.** Open the doc in Docstride. Add comments as you read, on text or on visuals, then
   *Finish review → Submit review*.

   ![Submitting a review: every comment goes out together](docs/screenshots/review-submit.png)

3. **Revise.** The agent was waiting for your review (`wait_for_document_review`). It applies
   every comment in one draft revision and answers each thread. You see exactly what changed.

   ![The agent's revision: a diff of the spec and a reply on each thread](docs/screenshots/review-revision.png)

4. **Approve, plan, build.** Approving locks the spec. The agent proposes a plan grounded in the
   code, you accept it, and tasks are created and linked back to the sections they implement.

## Try it locally

You need Docker, and Claude Code or Antigravity (see [Antigravity](#antigravity) below).

1. Start Docstride:

   ```bash
   git clone https://github.com/hvoguetech/Docstride.git && cd Docstride
   docker compose up -d --build
   ```

   Open http://localhost:3000 and sign in as `alice@example.com` / `password123` (demo data).
   Agents connect to http://localhost:4000/mcp. It's three containers: the database, the API
   (which also serves the MCP endpoint) and the web app.

   Stop it with `docker compose down` (add `-v` to wipe the data). Optional settings go in a
   `.env` file next to `docker-compose.yml`: `ANTHROPIC_API_KEY` for the AI features,
   `SEED_DEMO_DATA=false` for an empty install.

2. Give Claude Code its own identity: open your workspace's **Team** page, choose
   **Create agent** (e.g. "Claude Code") and copy its key (`gpc_…`, shown once). Its edits and
   replies then show up as the agent's, and it can't approve anything: sign-offs stay with
   people.

3. Install the Claude Code plugin. It adds the `brainstorm-prd` skill and connects the
   Docstride MCP server:

   ```bash
   export DOCSTRIDE_API_KEY=gpc_...          # the key from step 2
   export DOCSTRIDE_OWNER=alice DOCSTRIDE_REPO=demo-project
   claude
   ```

   Then, inside Claude Code:

   ```
   /plugin marketplace add hvoguetech/Docstride
   /plugin install docstride@docstride
   ```

4. Ask for a PRD: *"Brainstorm a PRD for … from my notes in ~/Obsidian/Product"*.

The plugin's MCP server defaults to the local one. To use a hosted Docstride, set
`DOCSTRIDE_MCP_URL=https://<your-docstride-host>/mcp`.

### Without the plugin

Add the server to your project's `.mcp.json` yourself:

```json
{
  "mcpServers": {
    "ros": {
      "type": "http",
      "url": "http://localhost:4000/mcp",
      "headers": {
        "X-API-Key": "${DOCSTRIDE_API_KEY}",
        "X-GPM-Owner": "alice",
        "X-GPM-Repo": "demo-project"
      }
    }
  }
}
```

The skill is in [`plugins/docstride/skills/brainstorm-prd`](plugins/docstride/skills/brainstorm-prd);
copy it to `~/.claude/skills/`. Any MCP client works with the server; see
[`docs/MCP.md`](docs/MCP.md) for every tool.

### Antigravity

Antigravity reads the same skill format and connects to the same MCP server.

1. Copy the skill into your project, or into `~/.gemini/config/skills/` for every project
   (older Antigravity builds read `~/.gemini/antigravity/skills/`):

   ```bash
   mkdir -p .agents/skills && cp -r plugins/docstride/skills/brainstorm-prd .agents/skills/
   ```

2. Add the server to `.agents/mcp_config.json` in your project (or `~/.gemini/config/mcp_config.json`
   for every project). Remote servers use `serverUrl`:

   ```json
   {
     "mcpServers": {
       "ros": {
         "serverUrl": "http://localhost:4000/mcp",
         "headers": {
           "X-API-Key": "gpc_...",
           "X-GPM-Owner": "alice",
           "X-GPM-Repo": "demo-project"
         }
       }
     }
   }
   ```

   Put the key in directly: environment variables in this file may not be expanded. Keep the file
   out of git if it lives in the project. A project-level file only loads once you trust the folder.

3. Ask for a PRD, or type `/brainstorm-prd`.

The paths above are from Antigravity's docs as of December 2026, and they've moved before. If the
skill or server doesn't show up, check [Agent skills](https://antigravity.google/docs/skills) and
[MCP](https://antigravity.google/docs/mcp).

## Also in the box

When a spec is approved, its work goes into a built-in tracker: issues with review rounds,
boards, epics and features, milestones and releases. It's there so every task stays linked to
the spec it came from, and so you can see what's built, what isn't and what has drifted.

![The issues list](docs/screenshots/issues.png)

## Developing Docstride

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the stack, running from source, tests and
the repository layout. The [user guide](apps/web/docs/USER_GUIDE.md) covers the app in depth.
