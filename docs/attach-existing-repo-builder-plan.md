# Attach‑Existing‑Repo Builder Mode — Design & Plan (atlas #259 follow‑on)

**Status:** design · **Owner:** builder/preview track · **Depends on:** freestyle‑svc (live), GitHub
App integration, `code_index`, `structured_output` (single‑source parser — done)

## 1. Goal

Let a user **attach an existing GitHub repository** in builder mode. We check it out into a
Freestyle VM, **scan it** to learn how to build/run it *and* what it contains, run it as a live
preview, and let the agent **enhance the same repo** — promoting changes back as a **pull request**.

This turns builder mode from "generate a greenfield app we control" into "**run and evolve an app we
don't control**." That is qualitatively harder (see §11) and the value hinges on the env/secrets and
"it actually runs" problems, not on the plumbing.

## 2. Non‑goals & the hard constraint

- **Must not change the current spec workflow.** Spec authoring/decomposition (`spec_writer`,
  `spec_planner`) and the greenfield preview path stay behaviorally identical. This is enforced, not
  hoped — see §10.
- Not building a general CI/hosting platform. Preview = a live dev server for iteration, not prod.
- Not supporting every stack in P1. Node/Next first (highest success rate).
- Not auto‑pushing to `main`/default — **PR‑only**, human‑gated.

## 3. Reuse map — most of the plumbing already exists

| Need | Existing component | Gap |
| --- | --- | --- |
| Connect a **private** repo + tokens | `WorkspaceGitHubConfig` / `WorkspaceGitHubInstall` (GitHub App, on‑demand **installation tokens**); `docs/github-app-setup.md` | wire token into freestyle‑svc clone/push |
| **Understand** the code (to enhance) | `code_index` / `code_chunk` (semantic index) | index a connected repo on attach |
| **Run/serve** the app | `freestyle-svc` (`with`‑runtime + programmatic clone→install→dev→domain; validated) | `project_type` → richer **run recipe** |
| Route work | `execution_router` (intents → `preview`/`coding_agent`) | additive **new intent**, flag‑gated |
| Parse LLM JSON | `structured_output.extract_json` (single‑source — **done**) | — |
| Cloud palette | `tech_stack.py` | **not** a run detector — new work (§6) |

**The genuinely new piece is the scan → run‑recipe detector (§6) and the code‑grounded spec seam
(§8).** Everything else is wiring existing parts.

## 4. User flow (P1)

1. **Connect** — user picks an installed GitHub repo (GitHub App install already gives us
   `installation_id` + repo selection). We store a `ConnectedRepo` (§9).
2. **Scan** — shallow clone in a VM (or via the GitHub API tree) → produce a **run recipe** +
   **confidence**, and kick off a **code index**.
3. **Confirm** — show the detected recipe (install/dev/port/env/subdir); user edits/confirms. This
   cheap gate avoids burning VM minutes on a wrong guess.
4. **Preview** — freestyle‑svc provisions a VM using the recipe (reusing a warm VM per repo), clones
   with the installation token, injects env (+ optional Neon DB), runs the dev server → live URL.
5. **Enhance** — user prompt → code‑grounded spec/plan (§8) → agent edits in the VM → dev server
   hot‑reloads → preview updates.
6. **Promote** — commit to a branch + open a **PR** (least‑privilege token, human review).

## 5. Scan produces TWO outputs

1. **Run recipe** — how to boot it (§6/§7). Consumed by freestyle‑svc.
2. **Code map** — how to *enhance* it: architecture, entry points, conventions, tests. This is
   `code_index`'s job; it feeds the code‑grounded `SpecContext` (§8).

## 6. Run‑recipe detection

**Strategy:** deterministic markers first (fast, free, ~80%), LLM to resolve the messy tail, always
with a **confidence score** and a **user‑confirm** step. *Prefer signals the repo already gives you*
over guessing.

Signals, in priority order:
- **Explicit run contracts:** `Dockerfile`, `.devcontainer/devcontainer.json`, `docker-compose.yml`,
  `Procfile`, `Makefile`, README "getting started". (Best — use them verbatim when present.)
- **Manifests:** `package.json` (+ `scripts`), `requirements.txt`/`pyproject.toml`, `pom.xml`/
  `build.gradle`, `go.mod`, `Gemfile`.
- **Package manager:** lockfile (`package-lock`/`pnpm-lock`/`yarn.lock`/`bun.lockb`).
- **Framework:** deps → Next/Vite/Remix/Astro (node), Django/Flask/FastAPI (py), Spring Boot (java).
- **Runtime version:** `.nvmrc`/`engines`, `.python-version`, `.tool-versions`.
- **Port:** framework default or config/env.
- **Env schema:** `.env.example` / referenced `process.env.*` / `os.environ`.
- **DB + migrations:** ORM config (Prisma/Alembic/…), migration command.
- **Monorepo:** workspaces/turbo/nx → which app + subdir.

**LLM step:** feed the file tree + key configs (manifest, compose, README, `.env.example`) to the
model via `structured_output.extract_json` → a recipe object + confidence + reasoning. Deterministic
detectors set fields with high confidence; the LLM only fills gaps/ambiguity.

## 7. Run‑recipe schema (the contract freestyle‑svc consumes)

```jsonc
{
  "projectType": "nextjs|node|python|java-spring-boot|other",
  "runtimes":   ["node@20", "python@3.12"],   // → freestyle `with:{...}` builders
  "subdir":     "apps/web",                     // monorepo app root (default ".")
  "packageManager": "pnpm",
  "install":    "pnpm install",
  "build":      "pnpm prisma generate",         // optional pre-dev step
  "dev":        "pnpm dev",                      // long-running; bound to 0.0.0.0
  "port":       3000,
  "env":        { "required": ["DATABASE_URL","STRIPE_KEY"], "provided": {...} },
  "database":   { "needed": true, "provider": "neon", "migrate": "pnpm prisma migrate deploy" },
  "confidence": 0.82,
  "source":     "deterministic|llm|user"        // per-field provenance
}
```

`freestyle-svc` change (§10, **backward‑compatible**): `createPreview` accepts an **optional**
`runRecipe`. Absent → today's `project_type` + stack‑defaults path (unchanged). Present → drives
`with` runtimes, `subdir`, install/build/dev, port, migrations.

## 8. The code‑grounded spec seam (the ONLY bifurcation)

Per the isolation discussion: one pipeline, fork only at **context‑in** and **evaluate‑out**.

```
context assembly → stream_llm(on_delta) → structured_output.parse → persist/events
  (VARIANT)         (shared)               (shared, done)            (shared)
                                                    ↑
                                    + evaluate_against_code (VARIANT, additive, repo-only)
```

- **`SpecContext` provider** (injected into the existing engine; NOT a forked engine):
  - `GreenfieldContext` = today's prompt assembly (unchanged).
  - `RepoGroundedContext` = today's context **+** repo scan summary **+** relevant `code_index`
    chunks **+** architecture. Only the prompt/context changes.
- **`evaluate_against_code`** = additive post‑parse step, repo‑only (does this feature already
  exist? which files does it touch? conflicts?). Never touches the shared parser.

Selection is by "is a repo attached?" and is **flag‑gated**. There remains exactly one streaming
loop and one parser.

## 9. Data model (additive only)

- **`ConnectedRepo`** (new table): `workspace_id`, `repository_id`, `installation_id`, `github_full_name`,
  `default_branch`, `run_recipe` (JSONB), `recipe_confidence`, `scan_status`, `index_status`,
  `active_vm_id` (warm‑VM reuse), timestamps.
- No changes to `Document`/revision/acceptance‑criteria/spec tables. Recipe lives on `ConnectedRepo`
  (or a `repositories` column), never on spec data.
- Migration is additive (new table/columns) — the spec workflow reads/writes nothing new.

## 10. Isolation & regression strategy (how "doesn't touch the spec workflow" is enforced)

1. **Additive router branch.** `execution_router._decide` priority + defaults stay byte‑for‑byte.
   Attach‑repo enters as a new explicit intent, never altering existing intent→route mapping or the
   default. (New intent added to `_INTERACTIVE_INTENTS` is additive.)
2. **Backward‑compatible freestyle‑svc contract.** `runRecipe` optional; no recipe → today's path.
   A contract test pins `create_preview({project_type})` behavior.
3. **Feature flag, off by default.** The whole attach‑repo entry (connect UI, scan, recipe,
   `RepoGroundedContext`) is gated. Off = new code is unreachable; instant kill switch.
4. **Single‑source core (done).** `stream_llm` + `structured_output` are the shared pipeline; the
   repo path is a *caller*, not a copy.
5. **Regression gate = existing suites green.** `test_execution_router`, `test_preview_route`,
   `test_spec_planner/structure/scoring`, `test_structured_output` must stay green on every change to
   shared code. Add characterization tests first where coverage is thin.

## 11. Challenges (ranked — where these features disappoint)

1. **Env & secrets — #1 killer.** Real apps need `DATABASE_URL` + third‑party secrets we don't have.
   Neon covers the DB; the rest needs an env‑input UX (import `.env` / form) + clear "missing X →
   partial preview" messaging.
2. **DB + migrations + multi‑service.** Neon branch is *empty* — detect + run migrations/seed.
   docker‑compose stacks (web+api+redis+worker) don't fit one VM + one dev command. Hard ceiling.
3. **"It doesn't just run."** Build steps, codegen, native/system deps, wrong runtime version,
   non‑3000 ports, monorepo "which app?". Detection is heuristic → **graceful failure** ("couldn't
   determine how to run this; give me the dev command/port").
4. **Cold‑build slowness — our Freestyle plan.** No persistent VMs, **no snapshots** (proven) → every
   provision is a cold clone+install (minutes). Mitigate: **reuse the warm VM per connected repo**
   (`ConnectedRepo.active_vm_id`), and evaluate a plan tier with snapshot caching.
5. **Write‑back safety.** Installation token scoped to the one repo; **PR‑only, never main**; human
   diff review at promote.
6. **Non‑web repos.** Libraries/CLIs/mobile — nothing to preview. Detect and decline gracefully.

## 12. Phasing

- **P1 — Connect + scan + preview (node/Next).** GitHub App connect → scan → recipe + confidence →
  confirm → boot preview (warm‑VM reuse), token‑authed clone. Neon optional. Flag‑gated.
- **P2 — Env/secrets + DB.** Env‑input UX; provision Neon; detect + run migrations. *This is what
  makes real apps actually work.*
- **P3 — Enhance loop + PR‑back.** `RepoGroundedContext` + `evaluate_against_code`; agent edits in
  VM; commit → branch → PR (least‑privilege, human‑gated).
- **P4 — Broaden.** python/java, monorepos, docker‑compose, Dockerfile/devcontainer‑driven runs.

## 13. Testing strategy

- **Unit:** run‑recipe detectors per fixture repo (a corpus of `package.json`/compose/manifest
  fixtures → expected recipe). `structured_output` (done).
- **Contract:** `create_preview` with/without `runRecipe` (backward‑compat).
- **Golden/characterization:** greenfield spec output unchanged; existing router/preview suites green.
- **Integration (manual, gated):** `freestyle-svc` smoke against a real Next.js repo (the
  `dist/smoke.js` harness already exists) — extend for recipe + token clone.

## 14. Open questions

- **"Enhance" scope:** agent‑driven feature‑add vs. user‑in‑the‑loop editing vs. both? Shifts weight
  between the code‑index/understanding side and the run/preview side.
- **Scan location:** shallow clone in a VM vs. GitHub API tree (cheaper, but less signal for build).
- **Env UX:** import the user's `.env`, a form from the detected schema, or a secrets vault ref?
- **VM lifecycle:** how long to keep a repo's warm VM; eviction/cost policy under `sticky`.
- **Freestyle plan:** do we upgrade for snapshots (warm caching) as repo count grows?
```
