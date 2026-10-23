# Atlas

A comprehensive project management system inspired by GitHub's Issues and Projects, built with modern web technologies.

## Features

- **Issues Management**: Create, assign, label, and track issues with timeline
- **Project Boards**: Kanban-style project management with drag-and-drop
- **Flexible Hierarchy**: Nested groups for organizing issues (epics, features, etc.)
- **Releases**: Track and plan releases with progress indicators
- **Document Management**: Rich text documents with revision history
- **File Management**: Upload and version files with folder organization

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
   - MinIO on http://localhost:9000

### Bundle analysis

```bash
pnpm analyze        # from the repo root (or apps/web)
```

Runs a production `next build` of `apps/web` with
[`@next/bundle-analyzer`](https://www.npmjs.com/package/@next/bundle-analyzer) enabled and opens
interactive treemaps in your browser: nested rectangles per chunk → package → module, with
hover sizes, click-to-zoom, search, and a sidebar to toggle chunks and switch between
**Stat / Parsed / Gzipped** sizes.

There is one report per build target, written to `apps/web/.next/analyze/`. Switch between
client and server bundles by switching between these reports (all three open automatically):

| Report | Bundle |
|---|---|
| `client.html` | Browser JavaScript, what users download (usually the one to optimize) |
| `nodejs.html` | Server bundle (Node.js runtime: server components, route handlers, SSR) |
| `edge.html` | Edge runtime bundle (middleware) |

- `ANALYZE_OPEN=false pnpm analyze` writes the reports without opening a browser (CI).
- The analyzer only works with webpack builds; `next dev --turbopack` and Turbopack builds
  produce no report.
- Stop `next dev` first: `next build` writes to the same `.next/` directory.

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