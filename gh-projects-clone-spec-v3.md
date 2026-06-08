# GitHub Projects & Issues — End-to-End Specification

> **Version 3.0** — Adds **document/file management** and a **flexible nested hierarchy** for grouping issues (releases, epics, features, …).
> Stack: **Next.js 15 (App Router)** + Fastify + Prisma + PostgreSQL.
> Hand this document to Claude Code (or any other agent/engineer) as the source of truth.

---

## Changelog from v2

| Change | Why |
|---|---|
| Added **Group** entity (arbitrary nested hierarchy) and dedicated **Release** entity | Issues can roll up into Epics, Features, etc. of any depth; Releases are special and capped at one per issue |
| Added **Document**, **DocumentRevision**, **Folder**, **FileAsset**, **FileVersion** entities | Document management with folder tree and revision history |
| New API surface: `/groups`, `/releases`, `/docs`, `/folders`, `/files` | Full CRUD + tree operations |
| New web routes: `/[owner]/[repo]/groups`, `/releases`, `/docs` | UI for hierarchy and docs |
| Implementation phases re-sequenced; Phase 4 = Hierarchy, Phase 5 = Docs/Files | Slotted in without disrupting Phases 1–3 |

---

## 1. Project Overview

**Name:** `gh-projects-clone`

**Goal:** Build a GitHub-like project management system with:
- Issues (labels, milestones, assignees, comments, timeline)
- Projects / Kanban boards
- **Flexible nested groups** for organizing issues across releases, epics, features, etc.
- **Releases** as a constrained top-level grouping (one release per issue, max)
- **Documents and files** with folder hierarchy and revision history

### Tech Stack

| Layer | Choice |
|---|---|
| **Frontend** | **Next.js 15+ (App Router)** with TypeScript |
| **Styling** | Tailwind CSS + shadcn/ui primitives |
| **Client state / fetching** | TanStack Query (interactive areas only) |
| **Drag & drop** | `@dnd-kit/core` (Kanban + tree reordering) |
| **Rich text / markdown** | `react-markdown` + `remark-gfm` + `rehype-sanitize` for rendering; **TipTap** (ProseMirror-based) for the document editor |
| **Backend** | Node.js + TypeScript, Fastify, Prisma ORM |
| **Database** | PostgreSQL 16+ (uses `ltree` extension for hierarchy queries) |
| **File storage** | Local disk in dev; S3-compatible (MinIO for self-host, AWS S3 / R2 in prod) with presigned upload URLs |
| **Full-text search** | Postgres `tsvector` (documents, comments, issue titles/bodies) |
| **Auth** | JWT (access + refresh), bcrypt, httpOnly cookies |
| **Real-time (v2)** | `socket.io` |
| **Testing** | Vitest + Supertest (API), Vitest + RTL + Playwright (web) |
| **Containerization** | Docker + docker-compose |

---

## 2. Repository Layout (Monorepo)

```
gh-projects-clone/
├── apps/
│   ├── api/                         # Fastify + Prisma backend
│   │   ├── src/
│   │   │   ├── routes/
│   │   │   │   ├── auth.ts
│   │   │   │   ├── repos.ts
│   │   │   │   ├── issues.ts
│   │   │   │   ├── comments.ts
│   │   │   │   ├── labels.ts
│   │   │   │   ├── milestones.ts
│   │   │   │   ├── projects.ts
│   │   │   │   ├── groups.ts        # NEW
│   │   │   │   ├── releases.ts      # NEW
│   │   │   │   ├── folders.ts       # NEW
│   │   │   │   ├── documents.ts     # NEW
│   │   │   │   └── files.ts         # NEW (upload / download / versions)
│   │   │   ├── services/
│   │   │   ├── middleware/
│   │   │   ├── lib/
│   │   │   │   ├── storage.ts       # S3 / local disk abstraction
│   │   │   │   └── search.ts        # tsvector helpers
│   │   │   └── server.ts
│   │   ├── prisma/
│   │   │   ├── schema.prisma
│   │   │   ├── migrations/
│   │   │   └── seed.ts
│   │   └── package.json
│   └── web/                         # Next.js 15 App Router
│       ├── app/
│       │   ├── (auth)/
│       │   ├── (app)/
│       │   │   ├── layout.tsx
│       │   │   ├── page.tsx
│       │   │   ├── [owner]/
│       │   │   │   └── [repo]/
│       │   │   │       ├── page.tsx
│       │   │   │       ├── issues/
│       │   │   │       ├── labels/
│       │   │   │       ├── milestones/
│       │   │   │       ├── groups/           # NEW: nested tree view
│       │   │   │       │   ├── page.tsx
│       │   │   │       │   └── [groupId]/page.tsx
│       │   │   │       ├── releases/         # NEW
│       │   │   │       │   ├── page.tsx
│       │   │   │       │   └── [releaseId]/page.tsx
│       │   │   │       └── docs/             # NEW
│       │   │   │           ├── page.tsx              # Folder tree root
│       │   │   │           ├── folders/[folderId]/page.tsx
│       │   │   │           └── [docId]/page.tsx      # Doc viewer / editor
│       │   │   ├── projects/
│       │   │   └── settings/
│       │   └── globals.css
│       ├── components/
│       │   ├── ui/
│       │   ├── issues/
│       │   ├── projects/
│       │   ├── groups/             # NEW: TreeView, NodeRow, MoveDialog
│       │   ├── releases/           # NEW: ReleaseCard, ProgressBar
│       │   └── docs/               # NEW: TipTap editor, FolderTree, FileUploader, VersionHistory
│       ├── lib/
│       └── package.json
├── packages/
│   └── shared/                     # Zod schemas + types
├── docker-compose.yml              # postgres + minio + api + web
└── README.md
```

---

## 3. Core Domain Model

### 3.1 Existing entities (unchanged from v2)
**User, Repository, Issue, Label, IssueLabel, IssueAssignee, Milestone, Comment, Project, ProjectColumn, ProjectCard, Event** — see v2 spec, unchanged.

### 3.2 New entities

#### Group (arbitrary nested hierarchy)
Used to organize issues into epics, features, sub-features, or any other team-defined structure. **Depth is unlimited.**

- `id` (uuid, PK)
- `repositoryId` (FK → Repository)
- `parentId` (FK → Group, nullable) — null = top-level
- `name` (string)
- `description` (text, markdown, nullable)
- `kind` (string, optional label — e.g. `"epic"`, `"feature"`, `"theme"`; free-form, used only for display)
- `color` (hex string, optional)
- `state` (enum: `open` | `closed`)
- `position` (int) — order among siblings
- `path` (ltree) — materialized path for fast subtree queries (maintained by the API)
- `createdAt`, `updatedAt`

**Constraints & rules:**
- A group's parent must belong to the same `repositoryId`.
- Cycles are forbidden (a group cannot be its own ancestor).
- Deleting a group with children requires `?cascade=true` OR moves children to the deleted group's parent (configurable via query param).
- `path` is recomputed whenever `parentId` changes; the subtree's paths update in a single transaction.

#### IssueGroup (many-to-many join)
- `issueId` (FK → Issue)
- `groupId` (FK → Group)
- Composite PK: `(issueId, groupId)`
- Constraint: `Issue.repositoryId == Group.repositoryId`
- An issue can belong to **multiple groups** (e.g. one epic + one cross-cutting theme).

#### Release (constrained — at most one per issue)
- `id` (uuid, PK)
- `repositoryId` (FK → Repository)
- `name` (string) — e.g. `"v1.2.0"`, `"Q3 2025"`
- `description` (text, markdown, nullable)
- `state` (enum: `planned` | `in_progress` | `released` | `cancelled`)
- `targetDate` (date, nullable)
- `releasedAt` (timestamp, nullable)
- `createdAt`, `updatedAt`
- Unique: `(repositoryId, name)`

#### Issue updates
Add the following columns to the existing `Issue` entity:
- `releaseId` (FK → Release, **nullable**, max one) — enforces the one-release rule at the DB level via a normal nullable FK.

Releases are deliberately **flat** (not part of the Group hierarchy) because they represent a different axis: time/shipping, vs Groups which represent scope/composition.

#### Folder (document folder tree)
- `id` (uuid, PK)
- `repositoryId` (FK → Repository)
- `parentId` (FK → Folder, nullable) — null = repo root
- `name` (string)
- `path` (ltree) — same pattern as Group
- `createdAt`, `updatedAt`
- Unique within parent: `(parentId, name)`

#### Document
- `id` (uuid, PK)
- `repositoryId` (FK → Repository)
- `folderId` (FK → Folder, nullable) — null = root of docs
- `title` (string)
- `currentRevisionId` (FK → DocumentRevision, nullable) — pointer to head
- `authorId` (FK → User) — original author
- `createdAt`, `updatedAt`

#### DocumentRevision (immutable history)
- `id` (uuid, PK)
- `documentId` (FK → Document)
- `revisionNumber` (int, monotonically increasing per document, starts at 1)
- `editorId` (FK → User)
- `title` (string) — snapshot
- `contentJson` (jsonb) — TipTap/ProseMirror JSON
- `contentHtml` (text) — rendered HTML for read-only views and search
- `contentText` (text) — plain text extract for full-text search
- `summary` (string, nullable) — optional edit message ("Updated API section")
- `createdAt`

**Rules:**
- A revision is created on every save (the editor decides when to save; not on every keystroke).
- Revisions are **immutable** once created. Reverting creates a new revision whose content matches an older one.
- `Document.currentRevisionId` is always the latest revision unless explicitly reverted.

#### FileAsset (binary files: PDFs, images, attachments)
- `id` (uuid, PK)
- `repositoryId` (FK → Repository)
- `folderId` (FK → Folder, nullable)
- `name` (string) — display name
- `currentVersionId` (FK → FileVersion, nullable)
- `uploaderId` (FK → User)
- `createdAt`, `updatedAt`

#### FileVersion (immutable; supports overwrite-with-history)
- `id` (uuid, PK)
- `fileAssetId` (FK → FileAsset)
- `versionNumber` (int, monotonically increasing per asset, starts at 1)
- `storageKey` (string) — S3 key or local path
- `mimeType` (string)
- `sizeBytes` (bigint)
- `checksum` (string) — SHA-256
- `uploaderId` (FK → User)
- `createdAt`

**Rules:**
- Re-uploading the same `FileAsset.name` in the same folder creates a new `FileVersion` rather than a duplicate asset.
- File downloads always serve from `currentVersionId` unless `?version=N` is specified.

#### DocumentAttachment / IssueAttachment (optional join tables in v1)
Lightweight links between resources:
- `IssueDocument`: `issueId`, `documentId` — issue references a doc
- `IssueFile`: `issueId`, `fileAssetId` — issue references a file
- `DocumentReference`: `documentId`, `referencedDocumentId` — doc links to another doc (for backlink graph in v2)

### 3.3 ER summary (text)

```
Repository ─┬─< Issue ──< Comment
            │     │
            │     ├─ many-to-many ─ Group (self-referencing, unlimited depth)
            │     ├─ many-to-one ── Release   (max 1)
            │     ├─ many-to-many ─ Label
            │     ├─ many-to-many ─ Assignee (User)
            │     └─ many-to-one ── Milestone
            │
            ├─< Group (parentId → Group, ltree path)
            ├─< Release
            ├─< Label, Milestone
            ├─< Folder (parentId → Folder, ltree path)
            │     ├─< Document ──< DocumentRevision
            │     └─< FileAsset ──< FileVersion
            └─< Project ──< ProjectColumn ──< ProjectCard ─→ Issue (nullable)
```

### 3.4 Postgres extension

Enable `ltree`:

```sql
CREATE EXTENSION IF NOT EXISTS ltree;
```

Used on `Group.path` and `Folder.path` for fast `WHERE path <@ 'epic.feature_a'` subtree queries.

---

## 4. REST API Specification

All endpoints prefixed `/api/v1`. Auth as in v2 (Bearer token or httpOnly session cookie).

### 4.1 Existing endpoints
All v2 endpoints remain. Two additions to existing endpoints:

**Issues:**
- `POST /repos/:owner/:repo/issues` body now accepts `groups?: string[]` (array of group IDs) and `releaseId?: string`.
- `PATCH /repos/:owner/:repo/issues/:number` similarly accepts `groups?` and `releaseId?` (set to `null` to clear).
- `GET /repos/:owner/:repo/issues` filters now include `?group=<id>` (single, returns issues in this group **and any descendant group**) and `?release=<id>`.

### 4.2 Groups

| Method | Path | Description |
|---|---|---|
| POST | `/repos/:owner/:repo/groups` | Create `{name, parentId?, kind?, color?, description?}` |
| GET | `/repos/:owner/:repo/groups` | List all (returns flat list + computed `path`) |
| GET | `/repos/:owner/:repo/groups/tree` | List as a nested tree structure |
| GET | `/groups/:id` | Get details including children count and issues count (direct + transitive) |
| PATCH | `/groups/:id` | Update name/kind/color/description/state |
| PATCH | `/groups/:id/move` | Move under a new parent `{parentId, position}` |
| DELETE | `/groups/:id` | Delete (`?cascade=true` removes subtree; default reparents children) |
| GET | `/groups/:id/issues` | List issues directly in this group (use `?includeDescendants=true` to include subtree) |

**Move endpoint** validates no cycles, recomputes `path` for the moved node and all descendants in one transaction.

### 4.3 Releases

| Method | Path | Description |
|---|---|---|
| POST | `/repos/:owner/:repo/releases` | Create `{name, description?, targetDate?}` |
| GET | `/repos/:owner/:repo/releases` | List (`?state=`) |
| GET | `/releases/:id` | Detail with issue counts (open/closed) and progress percentage |
| PATCH | `/releases/:id` | Update name/description/targetDate/state |
| POST | `/releases/:id/ship` | Transition to `released` and set `releasedAt = now()` |
| DELETE | `/releases/:id` | Delete (issues lose their releaseId; no cascade) |
| GET | `/releases/:id/issues` | List all issues in this release |

### 4.4 Folders

| Method | Path | Description |
|---|---|---|
| POST | `/repos/:owner/:repo/folders` | Create `{name, parentId?}` |
| GET | `/repos/:owner/:repo/folders` | Flat list with paths |
| GET | `/repos/:owner/:repo/folders/tree` | Nested tree |
| PATCH | `/folders/:id` | Rename |
| PATCH | `/folders/:id/move` | Move `{parentId}` |
| DELETE | `/folders/:id` | Delete (`?cascade=true` deletes contents; default = 409 if non-empty) |
| GET | `/folders/:id/contents` | List child folders, documents, and file assets |

### 4.5 Documents

| Method | Path | Description |
|---|---|---|
| POST | `/repos/:owner/:repo/documents` | Create `{title, folderId?, contentJson?, contentHtml?, contentText?, summary?}` → creates Document + revision #1 |
| GET | `/repos/:owner/:repo/documents` | List (filters: `?folderId=`, `?q=` full-text) |
| GET | `/documents/:id` | Get current revision content |
| GET | `/documents/:id?revision=N` | Get specific revision |
| PATCH | `/documents/:id` | Update title/folder only (content goes via new revision) |
| POST | `/documents/:id/revisions` | Save new revision `{title, contentJson, contentHtml, contentText, summary?}` |
| GET | `/documents/:id/revisions` | List revision history (id, number, editor, summary, createdAt) |
| POST | `/documents/:id/revert` | Revert to revision N `{revisionNumber}` — creates a new revision copying old content |
| DELETE | `/documents/:id` | Delete document and all revisions |

**Concurrency:** PATCH and POST-revision endpoints accept an optional `ifMatchRevisionNumber` field. If supplied and stale, server returns **409 Conflict** with the current revision number; the client should fetch, rebase the user's edits, and retry. (No automatic merge in v1.)

### 4.6 Files

Files use a **two-step upload** for size and security:

| Method | Path | Description |
|---|---|---|
| POST | `/repos/:owner/:repo/files/presign` | Request upload URL `{name, mimeType, sizeBytes, folderId?, replaceAssetId?}` → returns `{uploadUrl, storageKey, expiresIn}` |
| POST | `/repos/:owner/:repo/files/commit` | After upload completes: `{storageKey, name, mimeType, sizeBytes, checksum, folderId?, replaceAssetId?}` → creates FileAsset + FileVersion (or new version if replacing) |
| GET | `/repos/:owner/:repo/files` | List (`?folderId=`) |
| GET | `/files/:id` | Asset metadata + version list |
| GET | `/files/:id/download` | 302 to presigned download URL (defaults to current version; `?version=N` for older) |
| GET | `/files/:id/versions` | Version history |
| PATCH | `/files/:id` | Rename or move folder |
| DELETE | `/files/:id` | Delete asset + all versions from storage |

**Local dev fallback:** when `STORAGE_DRIVER=local`, `presign` returns a one-shot URL pointing at the API itself, which accepts the upload, stores under `/var/data/uploads/`, and behaves identically.

### 4.7 Search

| Method | Path | Description |
|---|---|---|
| GET | `/repos/:owner/:repo/search` | `?q=&type=issues\|documents\|files\|all` — uses `tsvector` indexes |

---

## 5. Frontend Architecture (Next.js App Router)

### 5.1 Route map updates

| URL | File | Rendering | Notes |
|---|---|---|---|
| `/[owner]/[repo]/groups` | `groups/page.tsx` | Mixed | Server-renders flat list + counts; tree drag-reorder is Client |
| `/[owner]/[repo]/groups/[groupId]` | `groups/[groupId]/page.tsx` | Server | Group detail with breadcrumb path, children, issues |
| `/[owner]/[repo]/releases` | `releases/page.tsx` | Server | Cards with progress bars |
| `/[owner]/[repo]/releases/[releaseId]` | `releases/[releaseId]/page.tsx` | Server | Issue list grouped by state, ship button |
| `/[owner]/[repo]/docs` | `docs/page.tsx` | Server | Root folder contents |
| `/[owner]/[repo]/docs/folders/[folderId]` | `folders/[folderId]/page.tsx` | Server | Folder contents |
| `/[owner]/[repo]/docs/[docId]` | `docs/[docId]/page.tsx` | **Client** (editor) | TipTap editor; loads initial revision server-side via `initialData` prop |

### 5.2 Key new components

- **`<GroupTree />`** (Client) — recursive renderer with drag-reorder via `@dnd-kit/sortable`; expand/collapse persisted in URL `?expanded=`. Used in left sidebar of issues views to filter.
- **`<GroupBreadcrumb />`** (Server) — renders path like `Epic A › Feature B › Sub-feature C`.
- **`<IssueSidebar />`** — now includes a **Group picker** (multi-select with searchable tree) and a **Release picker** (single-select dropdown).
- **`<ReleaseProgressBar />`** — open/closed/total counts visualized.
- **`<FolderTree />`** (Client) — same tree component, reused for docs folders.
- **`<DocumentEditor />`** (Client) — TipTap-based, with toolbar, slash menu, image upload, autosave debounced at 3s, manual save button with optional summary message, "Saved as revision N" toast.
- **`<RevisionHistory />`** (Client) — side drawer with revision list, diff view (text-level for v1), "Revert to this revision" action.
- **`<FileUploader />`** (Client) — drag-drop area, calls `/files/presign` then PUTs to S3, then `/files/commit`. Shows progress bar.
- **`<VersionList />`** (Client) — file version history with download links.

### 5.3 Issue filtering with the group tree

The issues list page reads `?group=<id>` from `searchParams`. The API returns issues in that group **and all descendant groups** (via the `ltree` `<@` operator). The page shows a "Filtering by group: Epic A / Feature B" chip with a clear button.

### 5.4 Document editor specifics

- **TipTap extensions:** StarterKit, Image (uploads via `/files/presign`), Link, Table, CodeBlock with lowlight, Mention (for `@username` and `#123` issue refs).
- **Autosave:** every 3s of inactivity, sends a draft to `localStorage` only. **A "real" revision is only created on explicit Save** (`Cmd+S` or button). This avoids exploding the revision table.
- **Conflict handling:** when opening, the editor records `currentRevisionNumber`. On save, sends `ifMatchRevisionNumber`. On 409, shows a banner: "This doc was updated by someone else. View their changes / Force save my version."
- **Revert:** opens RevisionHistory, user picks a revision, clicks Revert; creates a new revision and reloads.

---

## 6. Business Rules (additions)

1. **Group hierarchy:**
   - Unlimited depth.
   - A group can be moved to any parent in the same repo, provided it does not create a cycle.
   - Issues are filtered by descendant inclusion: filtering by group `X` returns issues directly in `X` or in any descendant.
2. **Release constraint:** An issue has at most one `releaseId`. To "move" an issue between releases, PATCH the issue with the new `releaseId`. A timeline event of type `released` / `dereleased` is emitted.
3. **Folder hierarchy** mirrors Group hierarchy semantics (ltree, cycle prevention, cascade vs reparent on delete).
4. **Document revisions are immutable.** Editing creates a new revision. Reverting creates a new revision whose content matches an older one (never modifies history).
5. **File versions are immutable.** Re-uploading the same `name` in the same folder creates a new version on the existing asset; the previous binary in storage is retained.
6. **Permissions:**
   - Anyone with read access to the repo can read groups, releases, folders, documents, files.
   - Only repo owner (v1) can write any of them.
   - Document revisions retain their `editorId` regardless of subsequent permission changes.
7. **Search:** documents are indexed using `to_tsvector('english', title || ' ' || contentText)` with a GIN index. Issues use title + body + comments. Updated via Postgres trigger on insert/update of the relevant tables.

---

## 7. Non-Functional Requirements (additions)

- **File size limits:** 50 MB per file in v1 (configurable). Reject larger at `/files/presign`.
- **Allowed MIME types:** allowlist (images, PDFs, docs, archives, common text). Reject executables.
- **Virus scanning:** out of scope for v1; document this as a known gap.
- **Storage cleanup:** when a `FileAsset` is deleted, all `FileVersion` objects in S3 are deleted in a background job (immediate delete in v1 for simplicity).
- **Revision pruning:** none in v1. Document this as a future consideration (e.g. coalesce revisions older than 30 days).
- **Backups:** Postgres dumps cover all metadata; S3 bucket should have versioning enabled in prod.
- **Accessibility:** the tree components must be keyboard navigable (arrow keys, Enter to open, Space to select, drag via `@dnd-kit` keyboard sensor).

---

## 8. Implementation Plan (Phased)

### Phase 1 — Foundation
*(unchanged from v2)* Monorepo, Docker Postgres, User + Repository models, auth, Next.js shell with login/register.

### Phase 2 — Issues Core
*(unchanged from v2)* Issue, Label, Milestone, Comment, Event. Issues list, detail with timeline, label/milestone managers.

### Phase 3 — Projects (Kanban)
*(unchanged from v2)* Project, ProjectColumn, ProjectCard. Kanban board.

### Phase 4 — Hierarchy: Groups and Releases ⭐ NEW
- Enable `ltree` extension.
- Models: `Group`, `IssueGroup`, `Release`; add `Release.id` FK to Issue.
- Endpoints: `/groups/*` (CRUD + tree + move), `/releases/*` (CRUD + ship).
- Issue endpoint updates: accept `groups[]` and `releaseId` on create/update; new filter params.
- UI: `/groups` tree page with drag-reorder; `/releases` list + detail with progress bar; Issue sidebar Group + Release pickers; group filter chip on issues list.
- Tests: cycle prevention, subtree filtering, move with descendant path recomputation.

### Phase 5 — Documents and Files ⭐ NEW
- Models: `Folder`, `Document`, `DocumentRevision`, `FileAsset`, `FileVersion`.
- Storage abstraction: `LocalStorageDriver` and `S3StorageDriver`; docker-compose adds MinIO.
- Endpoints: `/folders/*`, `/documents/*` (with revisions + revert), `/files/presign`, `/files/commit`, `/files/:id/download`.
- UI: `/docs` folder tree + folder pages + document editor (TipTap) + revision history drawer + file uploader + version list.
- Full-text search index on documents and issues; `/search` endpoint and a basic results UI.
- Tests: revision creation, concurrent edit 409 handling, revert correctness, file presign + commit happy path, version increment on replace upload.

### Phase 6 — Polish
- Cross-resource linking UI: attach docs/files to issues; link issues from docs.
- Empty states, loading skeletons, error boundaries on all new routes.
- Keyboard shortcuts extended (`g g` for groups, `g r` for releases, `g d` for docs).
- Dark mode coverage for all new components.

### Phase 7 — Optional
- WebSocket updates (board moves, new comments, doc lock indicator showing "Alice is editing").
- Issue cross-references (`#123` auto-linkified in docs + comments).
- Real-time collaborative editing for docs (Yjs + TipTap collaboration extension) — only if/when needed; the schema already supports it.
- Document templates.
- Markdown export of documents.

---

## 9. Acceptance Criteria (samples — additions)

- A user can create a group "Auth Epic", add a child group "OAuth Feature", drag an issue into "OAuth Feature", and filtering issues by "Auth Epic" returns that issue.
- Moving "OAuth Feature" under a different epic updates the path of itself and any descendants; subtree filters still work.
- Attempting to make a group its own ancestor returns 422 with a clear error.
- An issue can be assigned to release `v1.2.0`; assigning a second release replaces the first (no two-release state ever exists).
- Saving a document creates revision N+1; opening revision history shows all prior versions; reverting creates a new revision matching the chosen old one.
- Two users editing the same document, second save returns 409 with the current revision number; client surfaces the conflict banner.
- Uploading `spec.pdf`, then uploading `spec.pdf` again into the same folder yields one FileAsset with two FileVersions; downloads default to the latest.
- Deleting a non-empty folder without `?cascade=true` returns 409.
- Full-text search for a term inside a document returns the document; opening it scrolls to / highlights the match (v1 may just open it).

---

## 10. Deliverables

- `pnpm dev` boots API on `:4000`, Next.js on `:3000`, MinIO on `:9000` (console `:9001`), Postgres.
- `docker-compose up` provides Postgres + MinIO.
- `pnpm --filter api seed` populates demo data including:
  - 2 users
  - 1 repo with 10 issues across labels and milestones
  - **3 nested groups** (Epic → 2 Features) with issues distributed
  - **2 releases**, one with issues assigned and one empty
  - **1 Kanban project** with cards
  - **A `/docs` folder tree** with 2 nested folders, 3 documents (one with 3 revisions), and 2 uploaded files (one with 2 versions)
- `pnpm test` runs all tests green.
- README covers: setup, architecture, "Server vs Client Components" guide, "How hierarchy works (ltree + paths)", and "How file uploads work (presign + commit)".

---

## 11. Starter Prompt for Claude Code

> Read `gh-projects-clone-spec.md`. Implement **Phase 1** only. Before writing any code, confirm the proposed directory structure with me. Then scaffold the monorepo, set up Docker Compose (Postgres + MinIO), define the Prisma schema for User and Repository (and enable the `ltree` extension migration even though no models use it yet), build the auth endpoints and middleware, and create the Next.js `(auth)` and `(app)` route groups with login/register pages using Server Actions. Stop after Phase 1 acceptance criteria are met and wait for review before starting Phase 2.

---
