# Docstride

A comprehensive project management system inspired by GitHub's Issues and Projects, built with modern web technologies.

![Docstride dashboard](docs/screenshots/dashboard.png)

## Features

- **Issues Management**: Create, assign, label, and track issues with timeline
- **Project Boards**: Kanban-style project management with drag-and-drop
- **Flexible Hierarchy**: Nested groups for organizing issues (epics, features, etc.)
- **Releases**: Track and plan releases with progress indicators
- **Document Management**: Rich text documents with revision history
- **File Management**: Upload and version files with folder organization

## Screenshots

Captured from a local run with the demo seed data (`SEED_DEMO_DATA=true`, signed in as `alice@example.com`).

| | |
|---|---|
| **Issues**: filter by label, assignee, milestone and release<br>![Issues](docs/screenshots/issues.png) | **Issue details**: phases, who's accountable, properties and links<br>![Issue details](docs/screenshots/issue-detail.png) |
| **Board**: Kanban columns with issue and note cards<br>![Board](docs/screenshots/board.png) | **Groups**: epics, themes and features in one hierarchy<br>![Groups](docs/screenshots/groups.png) |
| **Releases**: progress, milestones and target dates<br>![Releases](docs/screenshots/releases.png) | **Milestones**: sprint progress rolling up into releases<br>![Milestones](docs/screenshots/milestones.png) |
| **Projects**: every project in the workspace<br>![Projects](docs/screenshots/projects.png) | **Team settings**: members, roles, agents and invitations<br>![Team settings](docs/screenshots/settings-team.png) |
| **Preferences**: theme, accent, density and defaults<br>![Preferences](docs/screenshots/settings-preferences.png) | |

## Tech Stack

### Backend
- **FastAPI**: Modern Python web framework with automatic OpenAPI docs
- **SQLAlchemy**: Python SQL toolkit and Object-Relational Mapping
- **PostgreSQL**: Relational database with ltree extension for hierarchies
- **Alembic**: Database migration tool
- **JWT**: Secure authentication with refresh tokens

### Frontend
- **Next.js 15**: React framework with App Router and Server Components
- **TypeScript**: Type-safe development
- **Tailwind CSS**: Utility-first CSS framework
- **shadcn/ui**: Beautiful and accessible React components
- **TanStack Query**: Server state management for interactive components
- **@dnd-kit**: Accessible drag and drop

## Getting Started

### Prerequisites

- Node.js 18+
- Python 3.11+
- pnpm (recommended) or npm
- Docker and Docker Compose

### Run everything in Docker (quickest)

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

### Development Setup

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