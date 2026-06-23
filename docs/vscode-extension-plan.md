# VS Code Extension — Spec-Governance Human Client — Design & Implementation Spec

**Status:** design (no code yet — greenfield extension)
**Audience:** an implementing agent (Claude Code) + reviewers
**Companion to:** `spec-development-workflow.html`, `spec-gate-and-lock-plan.md`,
`spec-quality-gate-plan.md`, `domain-reasoning-engine-plan.md`
**Target package:** `apps/vscode/` (new)

---

## 0. How to read this spec (instructions for the implementing agent)

- This is the **human-in-the-loop** client. The **agent** side is already done by the MCP
  server (`apps/mcp/server.py`, 13 tools). **Do not reimplement claim / update-AC /
  close / report-blocker as agent flows** — those belong to MCP. This extension serves the
  **PM / engineer / reviewer** persona inside the IDE.
- There is **one backend** (`apps/api`, FastAPI). The web app (`apps/web`), the MCP server,
  and this extension are three clients of the same REST contract. **Reuse the API contract,
  not the web code** — do not import Next.js modules; write a thin typed TS client.
- Build **native-first**. VS Code primitives (TreeView, Commands, Status Bar, CodeLens,
  Comments API, diff editor, Quick Pick, Diagnostics) cover the vast majority of the UI.
  **Webviews are deferred** to Phase 4 and used only where a native primitive genuinely
  cannot serve (WYSIWYG editor, charts).
- Before coding each phase, read the real surfaces this spec cites (paths below). Verify the
  route/field still matches; if it has drifted, follow the code, not this doc, and note the
  drift.
- Ship each phase behind its own acceptance criteria (§9). Quality gates per phase, not at
  the end.

### Authoritative code references (verified at spec time)
| Concern | File:line |
|---|---|
| Auth dependency (JWT bearer) | `apps/api/app/middleware/auth.py:16` (`get_current_user`), `:46` (`get_current_user_or_api_key`) |
| Login / token issue | `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me` |
| Readiness transitions + human-only | `apps/api/app/api/documents.py` (`approve`, `request-changes`, `submit-for-review`, `resume-editing`; `_require_human` at `:1806`) |
| Readiness state machine | `apps/api/app/models/document.py:38` (`SPEC_READINESS_TRANSITIONS`) |
| Core models | `apps/api/app/models/document.py` (`Document` `:121`, `DocumentRevision` `:292`, `SpecSection` `:527`, `AcceptanceCriterion` `:599`) |
| Agent flows (MCP wraps these — reference only) | `apps/api/app/api/agent.py`; `apps/mcp/server.py` |
| Web data layer (pattern to mirror, not import) | `apps/web/lib/use-api.ts`, `apps/web/lib/query-keys.ts`, `apps/web/components/rich-text-editor.tsx` |

---

## 1. Goal

Put the **spec-governance human loop** where the work already happens — the IDE — so a PM or
engineer can author a spec, manage acceptance criteria, drive the readiness lifecycle, review
and approve, and watch agents execute, **without leaving VS Code** (or its forks Cursor /
Windsurf). The extension is the human counterpart to the MCP agent client: agents pick up
ready work through MCP; humans make it ready, and stay accountable, through this extension.

**Non-goal:** replacing the web app. The web app remains the full surface (admin, analytics,
fleet). The extension is a focused, native, low-friction governance client for the in-IDE
human.

---

## 2. Locked design decisions

| Decision | Choice | Rationale |
|---|---|---|
| Persona | **Human governance** (PM/engineer/reviewer) | Agent execution is already MCP's job; don't duplicate it. |
| UI strategy | **Native-first; webview deferred to Phase 4** | VS Code primitives cover findings, diffs, review, navigation, readiness. Webview is maintenance cost reserved for WYSIWYG/charts only. |
| Spec authoring format | **Markdown via native editor + preview** | `SpecSection.content` is already Markdown; `DocumentRevision.content_json.source` is the markdown string. Native Markdown editing is a 1:1 fit; WYSIWYG (TipTap) is an optional later reuse. |
| Backend coupling | **Thin typed REST client; reuse contract not code** | Keeps the extension independent of Next.js; one source of truth stays the API. |
| Auth | **JWT (email/password login) + optional `gpc_` API key, stored in `SecretStorage`, auto-refresh on 401** | Mirrors `apps/web` (`localStorage` JWT) but uses the secure IDE store. |
| Findings surface | **Designed now, capability-gated, built when the IR ships** | `ir_*`/`SpecFinding`/`SpecChallengeRun` do not exist yet. MVP uses `DocumentComment` via the Comments API instead. |
| Distribution | **VSIX + Marketplace-ready; must run in VS Code, Cursor, Windsurf** | Audience is agentic-IDE users; forks are VS Code-compatible. |

---

## 3. Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  VS Code / Cursor / Windsurf                                           │
│                                                                        │
│  Activity Bar ▸ "Spec Governance" view container                       │
│   ├─ Specs tree         (docs ▸ sections ▸ ACs, grouped by readiness)  │
│   ├─ Needs My Action     (in_review assigned to me, needs_rework I own) │
│   └─ Agent Runs          (read-only run/trace inspector)               │
│  Status Bar ▸ active spec readiness badge + lock state                 │
│  Editor    ▸ section-as-Markdown (native edit + preview), CodeLens,     │
│              inline Comments threads, revision diff                    │
│                                                                        │
│   src/api  ── thin typed client (bearer/SecretStorage, refresh) ───────┼──▶ FastAPI
│                                                                        │    /api/v1/...
└──────────────────────────────────────────────────────────────────────┘
         the agent reaches the SAME backend via apps/mcp (do not duplicate)
```

### 3.1 Native-primitive mapping (the heart of the build)

| Workflow surface | VS Code primitive | API it drives |
|---|---|---|
| Browse specs/sections/ACs | **TreeView** (`TreeDataProvider`) | `GET …/documents`, `…/sections`, sections carry ACs |
| Readiness state at a glance | **Tree item icons + Status Bar** | `Document.readiness`, `is_locked` |
| Edit a section | **Native Markdown editor** via a `FileSystemProvider` (scheme `gpcspec:`) + built-in Markdown preview | `PATCH …/sections/{id}` (write-back on save) |
| Inline section/doc actions | **CodeLens** above headings | readiness transitions, add-AC |
| Acceptance criteria + evidence | **Quick Pick / input box**, shown as tree children | `POST …/criteria`, `PATCH …/criteria/{id}` |
| Review threads on a spec | **Comments API** (`createCommentController`) | `GET/POST/PATCH …/comments` |
| Readiness transitions | **Commands** (palette + context menus), human-only ones clearly labelled | `submit-for-review` / `approve` / `request-changes` / `resume-editing` |
| Revision history / what changed | **Native diff editor** (`vscode.diff` + `TextDocumentContentProvider`, scheme `gpcrev:`) | `GET …/revisions` (diff `content_text`) |
| Watch agents work | **TreeView** (read-only) | `GET /runs/*`, `…/events`, blob fetch |
| **Findings (Phase 4, future)** | **Diagnostics → Problems panel** + **Code Actions** (accept→AC, waive) | future `ir_finding` endpoints; **capability-gated** |

> **Data synergy to exploit later:** when the IR ships, every finding carries a `span_ref`
> (char offsets into the revision's `content_text`, re-verified as a substring — see
> `spec-quality-gate-plan.md` §4.1). That offset range is exactly the `vscode.Range` a
> `Diagnostic` or inline `Comment` needs. Design the section `FileSystemProvider` so a
> document URI maps deterministically to `(document_id, revision_id)`, so a future finding's
> `span_ref` can be turned into a `Range` with no extra plumbing.

### 3.2 Why webview is deferred (and what would reopen it)

VS Code has no native **WYSIWYG rich-text** widget and no native **charting**. Those are the
*only* two surfaces that justify a webview. Both are Phase 4, both optional:
- **WYSIWYG editor:** reuse `apps/web/components/rich-text-editor.tsx` (TipTap, markdown
  in/out) inside a webview, only if users reject Markdown authoring. The data round-trips as
  markdown either way, so this is a pure UX upgrade, not a data change.
- **Dashboard charts:** a webview hosting a small Vite/React bundle + TanStack Query. Only if
  tree/status surfaces prove insufficient.

Until then: **zero webviews.**

---

## 4. Package layout (`apps/vscode/`)

```
apps/vscode/
  package.json            # manifest: engines.vscode, activationEvents, contributes
  tsconfig.json
  esbuild.mjs             # bundle src → dist/extension.js (CommonJS, external: vscode)
  .vscodeignore
  README.md
  src/
    extension.ts          # activate()/deactivate(): wire all providers + commands
    api/
      client.ts           # apiFetch<T>(method,path,body) — base URL, bearer, ApiError, 401→refresh
      auth.ts             # login(email,pw) / setApiKey / refresh / logout; SecretStorage
      endpoints.ts        # typed fns per route (documents, sections, criteria, reviews,
                          #   comments, readiness, issues, runs, context)
      types.ts            # TS interfaces mirroring backend schemas (Document, DocumentRevision,
                          #   SpecSection, AcceptanceCriterion, DocumentComment, Run, TraceEvent)
    state/
      session.ts          # current user (GET /auth/me), capability flags (findings? etc.)
      repoContext.ts      # active {owner, repo}; resolve from git remote or Quick Pick; persist
      store.ts            # lightweight observable cache + onDidChange events for trees
    views/
      specsTree.ts        # TreeDataProvider: readiness-group ▸ document ▸ section ▸ AC
      actionsTree.ts      # "Needs My Action"
      runsTree.ts         # agent-run inspector (runs ▸ events)
      statusBar.ts        # active-spec readiness + lock badge
    editing/
      sectionFs.ts        # FileSystemProvider (gpcspec:) — read/write a section as Markdown
      revisionFs.ts       # TextDocumentContentProvider (gpcrev:) — read-only revision text for diff
      codelens.ts         # CodeLensProvider for spec docs (readiness actions, per-section AC actions)
      comments.ts         # CommentController bound to DocumentComment threads
    commands/
      lifecycle.ts        # submitForReview, approve(human), requestChanges(human), resumeEditing
      sections.ts         # newSection, editSection, reorder, deleteSection, setSectionStatus
      criteria.ts         # addCriterion, editCriterion, setCriterionStatus(+evidence), waive(human)
      reviews.ts          # addComment, resolveComment, diffRevisions
      repo.ts             # setActiveRepo, login, logout, setApiUrl
    util/
      icons.ts, badges.ts # readiness/status → ThemeIcon + color
      errors.ts           # ApiError → user message; surface gate 409/423 detail verbatim
  tests/
    runTest.ts            # @vscode/test-electron entry
    suite/
      auth.test.ts, specsTree.test.ts, lifecycle.test.ts, sectionFs.test.ts, ...
```

### 4.1 `package.json` contributions (the manifest contract)

Implementing agent: declare these in `contributes`. Key items:

- **`viewsContainers.activitybar`**: one container `gpc-spec-governance` (icon).
- **`views`** in that container: `gpc.specs`, `gpc.needsMyAction`, `gpc.agentRuns`.
- **`commands`**: one per command in `src/commands/*` (namespaced `gpc.*`), with clear titles;
  human-only commands get a distinct category, e.g. `Spec Governance (Human)`.
- **`menus`**: `view/item/context` bindings (e.g. Approve on a `document` node in `in_review`);
  `editor/title` for diff/preview on a `gpcspec:` doc; `commandPalette` `when` clauses so
  irrelevant commands are hidden (e.g. hide Approve unless `gpc.activeDoc.readiness == in_review`).
- **`configuration`**: `gpc.apiUrl` (default `http://localhost:4000`), `gpc.defaultRepo`
  (`owner/repo`), `gpc.autoResolveRepoFromGitRemote` (bool, default true).
- **`activationEvents`**: `onView:gpc.specs`, `onCommand:gpc.login`, `workspaceContains`
  heuristics (a `.gpc`/git remote pointing at a known host) — avoid `*`.
- **`when`-context keys** the extension sets via `setContext`: `gpc.authenticated`,
  `gpc.activeDoc.readiness`, `gpc.activeDoc.locked`, `gpc.user.isHuman`, `gpc.caps.findings`.

---

## 5. API client + auth (Phase 0 foundation)

### 5.1 Transport (`api/client.ts`)
- `apiFetch<T>(method, path, body?)`: prefixes `gpc.apiUrl` + `/api/v1`; attaches
  `Authorization: Bearer <access>` (or `X-API-Key: <gpc_…>` if an API key is configured);
  JSON in/out; drops `undefined` body fields (mirror MCP `_request`).
- **Error model:** non-2xx → throw `ApiError {status, detail}`. **Do not swallow.** Surface
  `409` (gate block) and `423` (lock/claim refusal) details **verbatim** to the user — these
  are the accountability messages and must not be hidden (see `errors.ts`).
- **401 handling:** attempt one `POST /auth/refresh` with the stored refresh token; on success
  retry once; on failure clear tokens and prompt re-login.

### 5.2 Auth (`api/auth.ts`)
- `login(email, password)` → `POST /auth/login` → store `access_token` + `refresh_token` in
  `context.secrets` (`SecretStorage`), never in settings/globalState.
- `setApiKey(key)` → store a `gpc_…` agent key (alternative to login; useful for testing).
- `GET /auth/me` populates `session.user`; set `gpc.user.isHuman = (user_type === 'human')`.
- `logout()` clears secrets and context keys.

### 5.3 Repo context (`state/repoContext.ts`)
- Resolve active `{owner, repo}`: if `gpc.autoResolveRepoFromGitRemote`, parse the workspace's
  git `origin` remote; else use `gpc.defaultRepo`; else prompt a **Quick Pick** (list repos the
  user can see). Persist the choice per-workspace (`workspaceState`).
- Expose `requireRepo()` used by every command; if unset, run the picker first.

---

## 6. The core human loop (Phases 1–2)

This is the spine. A human must be able to take a spec from `draft` to `agent_ready` —
authoring, ACs, review, approval — entirely inside the IDE.

### 6.1 Specs tree (`views/specsTree.ts`)
- Top level: readiness groups (`draft`, `in_review`, `needs_rework`, `agent_ready`,
  `in_progress`, `done`) — each a collapsible node showing a count.
- Document node: title + readiness icon + 🔒 if `is_locked`; context menu = the legal
  transitions for its current `readiness` (compute from `SPEC_READINESS_TRANSITIONS`; mark
  `approve`/`request-changes` as human-only and disable when `!gpc.user.isHuman`).
- Section node: title + status icon (`not_started`/`in_progress`/`implemented`/`reviewed`);
  opening it opens the `gpcspec:` markdown document.
- AC node (leaf under section): description + category + status icon; `met`/`waived` show
  evidence on hover.
- Refresh on focus + on any successful mutation (store `onDidChange`).

### 6.2 Section authoring (`editing/sectionFs.ts`)
- A `FileSystemProvider` registered for scheme `gpcspec:`; URI encodes
  `gpcspec:/{owner}/{repo}/{document_id}/{section_id}.md`.
- `readFile` → `GET …/sections/{id}` returns `content` (Markdown) as bytes.
- `writeFile` (on save) → `PATCH …/sections/{id}` with `{content}`. Block the save with a
  clear message if the parent doc is locked (`is_locked` and readiness ∈ {`agent_ready`,
  `in_progress`}). Native Markdown preview "just works" since content is Markdown.
- New section: `commands/sections.ts#newSection` → input box (title) → `POST …/sections` →
  open it.

### 6.3 Acceptance criteria (`commands/criteria.ts`)
- `addCriterion`: Quick Pick category (`functional|performance|security|ux`) → input
  (description) → `POST …/sections/{id}/criteria`.
- `setCriterionStatus`: Quick Pick (`not_met|met|waived`). For `met`/`waived` **require
  evidence** (input box; backend requires it) — `PATCH …/criteria/{ac_id}`. `waived` is a
  **human-only** accountability action; disable for agent users and label it as such.

### 6.4 Readiness transitions (`commands/lifecycle.ts`)
| Command | Route | Who | Pre-check surfaced |
|---|---|---|---|
| `gpc.submitForReview` | `POST …/submit-for-review` | PM/any human | every section needs ≥1 AC (409 → list offending sections) |
| `gpc.approve` | `POST …/approve` | **human only** | AC bar + all comments resolved; on success doc shows 🔒 |
| `gpc.requestChanges` | `POST …/request-changes` | **human only** | prompt for comment/reason |
| `gpc.resumeEditing` | `POST …/resume-editing` | PM/any human | — |

On any `409`/`423`, render the backend `detail` as a warning notification with an action
button that navigates to the blocking item (e.g. "Open section missing AC").

### 6.5 Review comments (`editing/comments.ts`)
- A `CommentController` scoped to the open `gpcspec:` doc; threads are `DocumentComment` rows.
- `GET …/comments` populates threads; `POST …/comments` adds; `PATCH …/comments/{id}`
  resolves. An **unresolved** comment is what `approve` blocks on — show that linkage in the
  thread UI ("blocks approval until resolved").

---

## 7. Inspector & diffs (Phase 3)

- **Agent Runs tree (`views/runsTree.ts`)** — read-only. `GET /runs?...` → run nodes
  (status, model, tokens, outcome) → expand to `GET /runs/{id}/events` trace events; a
  "View transcript" action fetches the blob (`…/events/{id}/blob`) into a read-only doc. This
  is the human's window into what the agent did against their spec.
- **Revision diff (`editing/revisionFs.ts` + `commands/reviews.ts#diffRevisions`)** — pick two
  revisions (`GET …/revisions`) → `vscode.diff(gpcrev:…/A, gpcrev:…/B)` over `content_text`.
  Native diff editor, zero webview.
- **Needs My Action tree (`views/actionsTree.ts`)** — docs `in_review` where the user is the
  assigned reviewer + `needs_rework` the user owns; the reviewer's to-do list.

---

## 8. Future integrations (Phase 4 — design-ahead, capability-gated, not built now)

These depend on machinery that **does not exist yet** (`spec-quality-gate-plan.md`,
`domain-reasoning-engine-plan.md`). Build behind `gpc.caps.findings` (detected by probing for
the endpoint; **no-op cleanly when absent**). Do **not** block MVP on these.

1. **Findings → Diagnostics + Problems panel.** Map each `ir_finding`/`SpecFinding` to a
   `Diagnostic` anchored via `span_ref` → `Range`; severity `blocking→Error`,
   `advisory→Warning`/`Information`. The Problems panel becomes the findings list for free.
2. **Accept / Waive as Code Actions.** Lightbulb on a finding diagnostic: "Accept → create
   AC", "Waive (human)". Reuses §6.3 criteria flow.
3. **Cross-spec conflict diffs.** Render a consistency conflict (`v2.1` vs `v2.3`, payload
   divergence) as a two-document `vscode.diff` using the IR's `left_doc`/`right_doc`.
4. **WYSIWYG editor webview** (optional) — embed TipTap from `apps/web`; markdown round-trip.
5. **Dashboard charts webview** (optional) — only if tree/status surfaces are insufficient.

---

## 9. Phasing & acceptance criteria

Each phase is shippable and independently valuable.

| Phase | Scope | Acceptance criteria |
|---|---|---|
| **P0 — Scaffold & auth** | Extension skeleton, `package.json` manifest, esbuild, API client, `SecretStorage` auth (login + API key + refresh), repo context resolution, status bar shows logged-in user. | • Extension activates with no errors in VS Code **and** Cursor.<br>• `gpc.login` authenticates; `GET /auth/me` shows the user in the status bar.<br>• A 401 triggers one silent refresh; a hard auth failure prompts re-login.<br>• Active `{owner,repo}` resolves from git remote or Quick Pick and persists. |
| **P1 — Read-only navigator** | Specs tree (readiness groups ▸ docs ▸ sections ▸ ACs), open section as read-only Markdown + preview, readiness/lock status bar, refresh. | • Tree faithfully reflects backend `readiness`, `is_locked`, section/AC status.<br>• Opening a section shows its Markdown with working native preview.<br>• Refresh reflects out-of-band changes made in the web app. |
| **P2 — Authoring & governance (core)** | Edit sections (FS write-back), new section, add/edit ACs with evidence, CodeLens actions, all four readiness transitions with human-only enforcement, Comments API threads. | • A human can drive a spec **draft → in_review → agent_ready** entirely in VS Code, including locking on approve.<br>• `approve`/`request-changes`/AC-`waive` are disabled/blocked for agent users.<br>• A gate block (missing AC, unresolved comment, lock) surfaces the backend `detail` and an action to jump to the blocker — nothing fails silently.<br>• Saving a section on a locked spec is refused with a clear message. |
| **P3 — Inspector & diffs** | Agent Runs tree (+ trace events + transcript blob), revision diff editor, Needs-My-Action tree. | • A reviewer can watch an agent run's events against their spec read-only.<br>• Any two revisions diff in the native diff editor.<br>• Needs-My-Action lists exactly the docs awaiting this user. |
| **P4 — Future (gated)** | Findings→Diagnostics, accept/waive code actions, conflict diffs, optional WYSIWYG/charts webviews. | • With findings endpoints **absent**, every P4 feature no-ops with no error.<br>• With them present, a finding appears in Problems anchored to its span; accept creates an AC. |

---

## 10. Cross-cutting requirements

- **Accountability fidelity.** The extension must never let an agent-type user perform a
  human-only action, and must never hide a gate refusal. Human-only: `approve`,
  `request-changes`, AC `waived` (mirror `_require_human`, `documents.py:1806`). This is the
  product's core principle (`accountability-sits-with-humans`) — treat it as a hard invariant,
  not UX polish.
- **No agent-flow duplication.** Do not implement claim/update-AC-as-agent/close — MCP owns
  them. (A human *may* claim/implement per the accountability map, but that is **out of MVP
  scope**; revisit in a later phase if demanded — see §12.)
- **Resilience.** Network/auth failures degrade gracefully (cached tree, clear status). The
  extension must be usable read-only when a mutation endpoint is down.
- **Fork compatibility.** No dependency on VS Code-proprietary APIs absent in Cursor/Windsurf;
  test activation in at least VS Code + Cursor.
- **Telemetry.** Off by default; if added, opt-in only.
- **Performance.** Lazy-load trees; paginate documents/runs; never block activation on network.

---

## 11. Testing

- **Integration tests** via `@vscode/test-electron` (`tests/suite/*`): drive the extension
  host against a **test backend** (point `gpc.apiUrl` at a disposable API + provisioned test
  DB — see the `dev-postgres-db-has-no-alembic-version-table` memory for spinning one up).
- Cover: auth + refresh; tree shape vs seeded data; section read/write round-trip via the FS
  provider; each readiness transition incl. the human-only refusals; gate-block surfacing
  (assert the `detail` reaches the user); diff provider.
- **No mocked HTTP for the core paths** — mirror the backend's own "real Postgres, real
  models" testing posture; mock only what's external to the assertion.
- CI: `npm run compile && npm test` (headless VS Code).

---

## 12. Open questions (resolve before/with P2)

1. **Human execution in-IDE.** Should a human be able to *claim and implement* work from the
   extension (the accountability map allows it), or is execution strictly agent/MCP/CLI?
   MVP assumes **governance-only**; reopening this adds a claim/implement surface in a later
   phase.
2. **Repo↔workspace mapping.** Auto-resolve `{owner,repo}` from the git remote (assumed
   default), or always explicit Quick Pick? Confirm the remote-URL → `owner/repo` parse rule.
3. **Auth UX.** Email/password login now; add OAuth/device-code later? Is there an existing
   web SSO whose token the extension could adopt instead of a second login?
4. **Findings readiness.** Which ships first — `spec-quality-gate-plan.md` IR or
   `domain-reasoning-engine-plan.md` findings? That decides what P4's diagnostics bind to.
5. **Marketplace vs internal VSIX.** Public listing, or internal distribution only (affects
   publisher id, telemetry, branding).

---

## 13. File-by-file change map (forward-looking)

| Area | Path | Change |
|---|---|---|
| Extension manifest | `apps/vscode/package.json` | new — engines.vscode, contributes (views, commands, menus, config) |
| Bundler | `apps/vscode/esbuild.mjs`, `tsconfig.json`, `.vscodeignore` | new |
| Entry | `apps/vscode/src/extension.ts` | new — activate/deactivate wiring |
| API client + auth | `apps/vscode/src/api/*` | new — client, auth (SecretStorage), endpoints, types |
| State | `apps/vscode/src/state/*` | new — session, repoContext, store |
| Views | `apps/vscode/src/views/*` | new — specsTree, actionsTree, runsTree, statusBar |
| Editing | `apps/vscode/src/editing/*` | new — sectionFs, revisionFs, codelens, comments |
| Commands | `apps/vscode/src/commands/*` | new — lifecycle, sections, criteria, reviews, repo |
| Tests | `apps/vscode/tests/*` | new — @vscode/test-electron suites |
| Backend | `apps/api/*` | **none expected for P0–P3** (extension consumes existing routes); only P4 findings need new endpoints, tracked under their own plans |
