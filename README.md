# Docstride

**Write PRDs your agents can actually build from.**

Claude Code drafts the spec from your own context. You review it visually in Docstride:
annotate as many sections as you like and submit them all at once. The agent applies the
whole batch in one revision. Once you approve the spec, the agent plans and builds against
that locked version, and you sign off on the result.

## Why

If you hand an agent a loose PRD, it builds the wrong thing confidently. Rewriting the spec
over and over in chat loses your reasoning: you can't see what you asked for, what changed, or
why. Then the work moves into a ticket tracker that knows nothing about the spec it came from.

Docstride keeps the spec at the centre of the loop:

- **Your agent is the harness.** Docstride does not import your notes. Claude Code already
  reads your Obsidian vault, your codebase and your docs. It drafts the PRD and publishes it
  to Docstride, recording which notes it drew on.
- **Review like a pull request, not a chat.** Highlight passages, leave comments across the
  whole doc, then submit them together. The agent gets one batch of feedback, revises once,
  replies to each comment and resolves it. You see the diff.
- **Humans hold the gates.** Agents draft, plan and build. Only people approve the spec,
  accept the plan and close the work, and the API enforces this for agent keys.
- **Traceability.** Acceptance criteria are pulled out of the spec. Tasks link back to the
  sections they implement. Coverage shows what is built, what is not, and what has drifted.

## How it works

```
  Your context (Obsidian, code, docs)
        │
        ▼
  ┌──────────────┐  publish draft   ┌───────────────────────────┐
  │ Claude Code  │ ───────────────▶ │ Docstride                 │
  │ brainstorm + │                  │ annotate many sections →  │
  │ draft PRD    │ ◀─────────────── │ submit review (one batch) │
  └──────────────┘  get the review  └───────────────────────────┘
        │  revise once, reply to and resolve each comment
        ▼
  You approve the spec ─▶ agent plans ─▶ you accept the plan ─▶ agent builds ─▶ you close
```

1. **Brainstorm and draft** in Claude Code with the `brainstorm-prd` skill. Install it with
   `cp -r skills/brainstorm-prd ~/.claude/skills/`. It asks questions, reads the context you
   point it to, and publishes the draft with its sources attached.
2. **Review** the spec in Docstride. Diagrams, data models and HTML mockups in the spec
   render inline. Use *Add to review* to collect comments, then *Submit review*.
3. **Revise.** The agent calls `get_document_review` over MCP, applies every comment in one
   revision, and replies to and resolves each thread.
4. **Approve, plan, build.** The approved spec becomes a locked, agent-ready contract. The
   agent proposes a plan grounded in the code, you accept it, and tasks are created and
   linked back to the spec.

## Connect Claude Code

Docstride exposes the whole loop as MCP tools (`apps/mcp`). Add the server to your
project's `.mcp.json` with an agent key (`gpc_…`) from **Settings → Agent Access**:

```json
{
  "mcpServers": {
    "ros": {
      "type": "http",
      "url": "https://<your-docstride-host>/mcp",
      "headers": {
        "X-API-Key": "${GPM_API_KEY}",
        "X-GPM-Owner": "<your-workspace-owner>",
        "X-GPM-Repo": "<your-project>"
      }
    }
  }
}
```

See the [user guide](apps/web/docs/USER_GUIDE.md) for setup details and
[`apps/mcp/README.md`](apps/mcp/README.md) for the full tool list.

## Also in the box

When a spec is approved, its work goes into a built-in tracker: issues with review rounds,
boards, nested groups (epics and features), milestones and releases. The tracker is there so
every task stays linked to the spec it came from. It isn't the product.

![Docstride dashboard](docs/screenshots/dashboard.png)

### Screenshots

Captured from a local run with the demo seed data (`SEED_DEMO_DATA=true`, signed in as `alice@example.com`).

| | |
|---|---|
| **Issues**: filter by label, assignee, milestone and release<br>![Issues](docs/screenshots/issues.png) | **Issue details**: phases, who's accountable, properties and links<br>![Issue details](docs/screenshots/issue-detail.png) |
| **Board**: Kanban columns with issue and note cards<br>![Board](docs/screenshots/board.png) | **Groups**: epics, themes and features in one hierarchy<br>![Groups](docs/screenshots/groups.png) |
| **Releases**: progress, milestones and target dates<br>![Releases](docs/screenshots/releases.png) | **Milestones**: sprint progress rolling up into releases<br>![Milestones](docs/screenshots/milestones.png) |
| **Projects**: every project in the workspace<br>![Projects](docs/screenshots/projects.png) | **Team settings**: members, roles, agents and invitations<br>![Team settings](docs/screenshots/settings-team.png) |
| **Preferences**: theme, accent, density and defaults<br>![Preferences](docs/screenshots/settings-preferences.png) | |

## For developers

### Tech stack

#### Backend
- **FastAPI**: Modern Python web framework with automatic OpenAPI docs
- **SQLAlchemy**: Python SQL toolkit and Object-Relational Mapping
- **PostgreSQL**: Relational database with ltree extension for hierarchies
- **Alembic**: Database migration tool
- **JWT**: Secure authentication with refresh tokens

#### Frontend
- **Next.js 15**: React framework with App Router and Server Components
- **TypeScript**: Type-safe development
- **Tailwind CSS**: Utility-first CSS framework
- **shadcn/ui**: Beautiful and accessible React components
- **TanStack Query**: Server state management for interactive components
- **@dnd-kit**: Accessible drag and drop

### Getting started

#### Prerequisites

- Node.js 18+
- Python 3.11+
- pnpm (recommended) or npm
- Docker and Docker Compose

#### Run everything in Docker (quickest)

```bash
docker compose -f docker-compose.yml -f docker-compose.full.yml up -d --build
```

This builds and starts postgres (with pgvector), redis, the api, a Celery worker, the
collaborative-editing server (hocuspocus) and the web app, and seeds demo data:

- Web: http://localhost:3000 (sign in as `alice@example.com` / `password123`)
- API: http://localhost:4000 (interactive docs at `/docs`)
- Collab: ws://localhost:1234 · Postgres: localhost:5434

Stop with `docker compose -f docker-compose.yml -f docker-compose.full.yml down`
(add `-v` to wipe the data). See the header of `docker-compose.full.yml` for details.

#### Development setup

1. **Clone the repository**
   ```bash
   git clone <repository-url>
   cd gh-projects-clone
   ```

2. **Install dependencies**
   ```bash
   pnpm install
   ```

3. **Start infrastructure**
   ```bash
   docker-compose up -d
   ```

4. **Setup backend**
   ```bash
   cd apps/api
   pip install -r requirements.txt
   alembic upgrade head
   python seed.py
   ```

5. **Start development servers**
   ```bash
   pnpm dev
   ```

   This will start:
   - API server on http://localhost:8000
   - Web frontend on http://localhost:3000
   - PostgreSQL on localhost:5432
   - MinIO on http://localhost:9000 (opt-in: `STORAGE_DRIVER=minio docker compose --profile minio up`; uploads go to local disk by default)

## Project Structure

```
gh-projects-clone/
├── apps/
│   ├── api/           # FastAPI backend
│   └── web/           # Next.js frontend
├── packages/
│   └── web-shared/    # Shared frontend utilities
├── docker-compose.yml # Development infrastructure
└── README.md
```

## API Documentation

When the API is running, visit http://localhost:8000/docs for the interactive OpenAPI documentation.

## Contributing

1. Follow the existing code style and patterns
2. Write tests for new features
3. Update documentation as needed
4. Submit pull requests for review

## License

MIT License - see LICENSE file for details