# CI/CD Multi-Stage Quality Gates — Design & Plan

Status: **design** (no code yet). Tracked under the beads epic
`ai-enalbed-git-project-management-c6g` (9 children, `c6g.1`–`c6g.9`). Composes the
existing gate machinery (`spec-gate-and-lock-plan.md`, `spec-quality-gate-plan.md`) rather
than adding a parallel one — the spec gates adjudicate the *spec corpus* before codegen;
this gate adjudicates the *running pipeline's output* (build/test/security) after codegen.

## 1. Problem / Goal

We can already block a spec from reaching `agent_ready` and block an issue from closing
without all acceptance criteria met-with-evidence (`gate_checker.py` baseline
`all_acceptance_criteria_met`). What we **cannot** do today is verify that evidence
*mechanically* or report on it: `LinkedPullRequest.ci_status`
(`apps/api/app/models/linked_pr.py`) exists as a field but nothing populates it, there is
no inbound surface for a CI pipeline to report results, and there is no test-case-level
record of what passed, failed, or flaked.

**Goal:** multi-stage quality gates that run in CI/CD (GitHub Actions), **report results
back into the platform**, and feed two enforcement altitudes:

1. **Issue scope** — a PR's pipeline gates the issue's close / PR merge.
2. **Release scope** — an aggregate run gates `Release.state → RELEASED`.

…with **test-case-granular** reporting ("which test failed how many times during which
run") and a **configurable** posture (annotate-and-override by default, hard-block opt-in
per repository).

## 2. Core thesis: identification ≠ verification

The decision that resolves the whole "when do we analyse the PRD for acceptance criteria"
question:

> **IDENTIFICATION** of acceptance criteria happens **once, at spec-authoring time**,
> before `agent_ready`. **VERIFICATION** of each criterion is what spans
> development → CI → review.

Acceptance criteria already live on `SpecSection` (`apps/api/app/models/document.py`), not
on the issue, with `status ∈ {not_met, met, waived}` and a required `evidence` field. They
are the **contract the agent implements against** — frozen at lock time. If criteria were
*identified* during development (by the developer or the agent), the agent would be
**grading its own homework**, which collapses the `accountability-sits-with-humans` model.
So:

- The agent **drafts** (reads docs attached to the issue, classifies each doc's purpose,
  extracts structured `AcceptanceCriterion` rows) — allowed.
- A human **releases** (`approve_spec`) — required, before `agent_ready` / claim.
- CI later **verifies** automated criteria mechanically and records evidence.

"Upload an `acceptance-criteria.md`" is just one *input* to the authoring step; it does not
change *when* criteria are identified, and the criteria still belong to the spec, not the
issue.

## 3. End-to-end pipeline

| # | Stage | Actor | Output | Scope |
|---|---|---|---|---|
| 0 | **Planning gate** — docs attached to issue; agent classifies purpose + extracts AC into `in_review`; human `approve_spec` → lock | human + agent | locked spec w/ AC | n/a |
| 1 | **Dev loop** — lint / typecheck / unit, fast local feedback | agent | `section_status` updates | issue |
| 2 | **CI on PR** — build, full tests, coverage, security; parse JUnit→JSON; POST to platform | GitHub Actions | `CIRun` + `TestResult` rows; `LinkedPullRequest.ci_status` | issue |
| 3 | **AC verification** — `automated:*` AC auto-flip to met-with-evidence on passing run; manual AC await human | system + human | AC `status=met` w/ evidence | issue |
| 4 | **Issue gate** — `ci_passed` + `all_acceptance_criteria_met` + `has_linked_pr(merged)` | gate | allow / block / annotate | issue |
| 5 | **Release gate** — `release_ci_passed` (both-rollup) on `Release.state → RELEASED` | gate | allow / block / annotate | release |

## 4. Data model (greenfield — Postgres)

Test reporting is entirely new; no `test_*` / `ci_*` model exists today. Three tables.

### 4.1 `ci_run` — one pipeline run, scoped to an issue or a release

```
ci_run
  id, repository_id
  scope            enum(issue | release)
  issue_id         FK issues   nullable   # scope=issue   (issue.release_id ties it to a release)
  release_id       FK releases nullable   # scope=release (apps/api/app/models/release.py)
  commit_sha, branch, pr_number
  github_run_id, github_run_url, workflow, job
  stage            enum CIStage           # see §5
  status           enum(queued|running|passed|failed|error)
  external_ref                            # idempotency, mirrors milestone/release external_ref
  started_at, finished_at
  unique (github_run_id, job)             # re-POST safe
```

### 4.2 `test_case` — stable identity across runs (STRICT composite key)

```
test_case
  id, repository_id
  file_path                  # repo-relative, e.g. "apps/api/tests/test_gate.py"
  class_name   nullable      # e.g. "TestCloseGate"
  test_name                  # e.g. "test_blocks_unmet_ac"
  params       nullable      # parametrized cases, e.g. "[scope=release]"
  identifier   = sha256("{file_path}::{class_name}::{test_name}[{params}]")   # dedupe key
  first_seen_run_id, created_at
  unique (repository_id, identifier)
```

> **Strict-identity tradeoff (decided):** a moved/renamed test is treated as a **new**
> `test_case`; failure history does **not** follow the rename. This is the correct default
> — it prevents flaky-history from silently merging across refactors. An optional
> `alias`/manual-merge can come later; it is explicitly **out of scope** for v1.

### 4.3 `test_result` — one row per case per run

```
test_result
  id, ci_run_id FK, test_case_id FK
  status        enum(passed|failed|skipped|error)
  duration_ms, retries
  failure_type, failure_message, stack_trace(truncated)
```

This answers **"which test failed how many times during which run"** directly: a query
over `test_result` joined to `ci_run`, grouped by `test_case_id`.

> **Volume note:** `test_result` is `N_tests × M_runs` — the fastest-growing table in the
> system. Retention is **decided up front**: raw `test_result` kept **90 days**, rollups
> (§4.4) kept indefinitely.

### 4.4 Flakiness rollup

Per `test_case` over a window: `run_count`, `fail_count`, `fail_rate`, and a **same-commit
flaky flag** (passed *and* failed on the same `commit_sha`). Ships first as a SQL **view**;
graduates to a materialized `test_case_stats` table when volume demands.

## 5. Stage taxonomy + AC verification method

**Fixed `CIStage` enum** (decided — not free-form):

```
CIStage: BUILD | LINT | UNIT_TEST | INTEGRATION_TEST | E2E_TEST | SECURITY_SCAN | COVERAGE
```

```
repository.required_ci_stages : CIStage[]   # only these gate; others are informational
```

**AC verification method** — add to `AcceptanceCriterion`:

```
verification_method : manual | automated:<test_identifier> | automated:<metric_query>
```

On ingest (§6), when the matching `test_result` passes in the issue-scoped run, the
`automated:*` criterion auto-flips to `met` with `evidence = github_run_url`. `manual`
criteria stay human-only. This plugs straight into the existing
`all_acceptance_criteria_met` baseline. The agent that extracts AC (§2) also *proposes* the
AC→test mapping; the human ratifies it in `approve_spec`.

### 5.1 Acceptance criterion format

An acceptance criterion is the **contract** — the smallest unit the gate adjudicates and
the anchor a test binds to. Its format is what makes mechanical verification possible; a
vague prose AC cannot be bound to a test or auto-flipped.

**Schema** (`AcceptanceCriterion` on `SpecSection`):

```
ref                  # NEW: stable, per-document, human ref ("AC-1", "AC-2", ...).
                     #      Assigned once at creation, NEVER renumbered on edit/reorder.
                     #      Tests bind to it (@verifies("AC-3")) and the traceability UI
                     #      points at it. The UUID id stays the canonical key.
description          # one ATOMIC, OBSERVABLE, TESTABLE assertion (see rules below)
category             # functional | performance | security | ux
status               # not_met | met | waived
verification_method  # manual | automated:<test_identifier> | automated:<metric_query>
evidence             # PR/CI/test URL — required for met & waived
```

**Content rules for `description`** (each maps to a downstream guarantee):

1. **Atomic** — one verifiable claim per AC. A compound "…and…and…" splits into multiple
   ACs, so a single test maps to a single criterion unambiguously.
2. **Observable outcome, not implementation** — "returns HTTP 403", not "the
   `check_domain()` function raises". Survives refactors; describes what the user gets.
3. **Measurable for non-functional** — `performance`/`security` ACs carry the threshold
   inline, which is what makes them `automated:<metric_query>`-able.

**Format by category:**

| category | format | example |
|---|---|---|
| functional | atomic outcome statement | "A user with a non-allowlisted email domain receives HTTP 403 on login." |
| security | observable, verifiable effect | "Every rejected login writes an audit row with actor email + reason." |
| performance | metric + threshold + condition | "`/auth/token` p95 latency < 300 ms at 50 rps." |
| ux | observable UI state | "The Google sign-in button renders on first paint of `/login`." |

**Separation of concerns:** the AC is the *assertion* (what must be true); the
*procedure* (given/when/then steps) lives on the bound `test_case_spec.steps` (§9), not on
the AC. The executed proof lives on `test_case`/`test_result` (§4). Three entities, one per
layer — do not conflate.

**Anti-patterns rejected at `approve_spec`:** compound ACs, vague/untestable ("login works
well"), implementation-coupled ("returns a dict"), and `performance` ACs with no threshold.
(Authoring validation — beyond the existing `verification_method` check — is tracked
separately; `ref` generation is implemented in `next_ac_ref`.)

## 6. Ingest endpoint

GitHub Actions parses JUnit XML to JSON **in-pipeline** (keeps the API out of XML parsing
and avoids storing raw artifacts) and POSTs:

```
POST /api/ci/runs        Auth: per-repo HMAC token (mirror the agent_webhook HMAC pattern)
{
  "scope": "issue",                      // or "release"
  "issue_number": 142,                   // or "release_name"
  "repository": "...",
  "commit_sha": "...", "branch": "...", "pr_number": 88,
  "github_run_id": "...", "github_run_url": "...", "workflow": "ci", "job": "test",
  "stages":  [{ "name": "UNIT_TEST", "status": "failed", "evidence_url": "..." }],
  "tests":   [{ "file_path": "...", "class_name": "...", "test_name": "...",
                "params": "...", "status": "failed", "duration_ms": 12, "retries": 1,
                "failure_type": "...", "failure_message": "..." }],
  "coverage": { "lines_pct": 81.2 },
  "ac_results": [{ "ac_ref": "...", "status": "met", "evidence_url": "..." }]   // optional
}
```

Idempotent on `(github_run_id, job)`. Upserts `ci_run`, dedupes `test_case` on
`identifier`, inserts `test_result`, updates `LinkedPullRequest.ci_status`, and applies any
`ac_results` auto-flips.

## 7. Gate wiring

Composes the existing `GateChecker` / `TransitionGate` machinery. Unknown condition types
already `return {passed: True}`, so adding conditions is additive and cannot regress
existing gates.

### 7.1 Issue gate — `ci_passed`

Passes iff the latest **issue-scoped** `ci_run` for every `required_ci_stages` stage has
`status = passed`. Bind it (with the existing `all_acceptance_criteria_met` and
`has_linked_pr` conditions) to the close / merge transition.

### 7.2 Release gate — `release_ci_passed` (BOTH-rollup, decided)

Passes iff **both**:

- (a) the latest **release-scoped** `ci_run` passed for every required stage, **and**
- (b) **every** issue with `release_id == this release` has its latest **issue-scoped**
  `ci_run` passing the required stages.

Wired into `Release.state → RELEASED`.

### 7.3 Gate mode — annotate vs block (per repo, decided)

```
repository.ci_gate_mode : annotate | block      # workspace default + repo override; default = annotate
```

- **annotate** (default): a failed stage writes `ci_status`, posts a PR annotation, but the
  transition **passes** — a human can proceed. Advisory gate.
- **block**: a failed *required* stage makes `ci_passed` / `release_ci_passed` fail,
  hard-blocking the transition until a human override.

The mode decides whether the gate condition is *enforcing* or *advisory*; the condition
logic is identical.

## 8. Reporting & dashboards

Two reporting layers, deliberately separate by purpose.

### 8.1 Native (Postgres-backed) reporting — gating-adjacent

The `test_result` table + flakiness rollup (§4.4) drive the in-platform PR annotations and
the test-case failure-history report (`c6g.8`). This is the surface that lives **next to the
gate**: queryable, deterministic, and tied to issues / releases / acceptance criteria. It is
the source of truth the gate reads.

### 8.2 Richer interactive dashboards via Allure

When we want **trends, run history, attachments** (screenshots / logs), and
**categorization** rather than a flat table, **Allure** is the go-to. It consumes JUnit XML
(among other formats) and generates a polished, interactive static site:

```
allure generate ./xml-results -o ./html-report
```

Because Allure reads the **same JUnit XML** the pipeline already produces — the same XML we
parse to JSON for `/api/ci/runs` (§6) — it is **purely additive**, with no extra test
instrumentation. The reusable GitHub Action (`c6g.9`) emits **both** outputs from one run:

1. the **JSON POST** to `/api/ci/runs` for gating + native reporting (§6), and
2. the **Allure HTML** report for deep human exploration, published as a build artifact /
   GitHub Pages site and linked from the run via `github_run_url`.

**Division of labour (load-bearing):** Postgres is the **source of truth the gate reads**;
Allure is the **presentation layer for humans** doing trend/triage analysis. We never gate
on Allure output, and Allure never becomes a second source of truth — exactly the same
posture the spec gate takes toward its read-index (`spec-quality-gate-plan.md` §4.3).

## 9. PRD → test-case extraction agent (authoring-time)

When a PRD/spec document is uploaded, run a **Claude Agent SDK** agent to extract a **test
plan** and surface it as reviewable **line items**. This is the bridge between the
acceptance criteria of §2 and the executed tests of §4 — it gives a human a concrete,
editable set of checks *before* a line of code is written, and seeds the
`automated:<test_id>` mappings (§5) that later let CI auto-flip criteria to met.

### 9.1 Three distinct entities (do not conflate)

| Entity | What it is | Produced by | Lives in |
|---|---|---|---|
| **Acceptance criterion** | the *contract* — what must be true | human-approved spec | `AcceptanceCriterion` on `SpecSection` |
| **Test-case spec** (these line items) | a *specified, not-yet-implemented* check that verifies a criterion | the extraction agent | `test_case_spec` (new, §9.2) |
| **Executed test case** | a real test that ran, reported from JUnit | CI pipeline | `test_case` / `test_result` (§4) |

The agent produces the **middle** one. Critically, a test-case spec has **no `file_path`**
(the code does not exist yet), so it must be a **separate entity** from the strict-identity
`test_case` in §4.2 — conflating them breaks strict identity. The spec is later **bound** to
the executed `test_case` once the test is implemented.

### 9.2 New entity — `test_case_spec`

```
test_case_spec
  id, document_id, section_id, repository_id
  title
  steps                    # given/when/then or step list
  category                 # functional | performance | security | ux   (mirrors AC category)
  source_span              # verbatim PRD span it was extracted from (evidence-anchored, re-verified substring)
  acceptance_criterion_id  FK nullable    # the AC this verifies
  bound_test_identifier    nullable       # links to executed test_case.identifier once implemented
  status                   # proposed | confirmed | rejected   (human-owned transition)
  authored_by_type         # 'agent'      (agent drafts; never auto-confirms)
```

### 9.3 The closed loop

```
PRD uploaded
   │  Claude Agent SDK agent (server-side, async on create_document / create_revision)
   ▼
test_case_spec line items ──reviewed/edited──► human ratifies at approve_spec
   │ maps to AcceptanceCriterion                     │ (proposes verification_method = automated:<id>)
   ▼                                                  ▼
developer/agent implements test ──► CI reports executed test_case ──► AC auto-flips to met (§5)
```

### 9.4 How it runs

- **Server-side internal agent**, distinct from the external coding agents that hit the
  `gpm` MCP (§10). Triggered **async** at the same choke points the spec gates hook —
  `create_document` / `create_revision`. A tool-using Agent SDK loop: read the doc →
  classify purpose (§2 / `c6g.7`) → emit `test_case_spec` line items with cited PRD spans.
- **Model:** default to the latest capable Claude (**Opus 4.8**, `claude-opus-4-8`) for
  extraction quality; **Sonnet 4.6** (`claude-sonnet-4-6`) if cost/throughput matters at
  scale. Pin at build time.
- **Accountability holds (`accountability-sits-with-humans`):** the agent **drafts** items
  in `proposed` — never `agent_ready`, never auto-`met`. A human curates / edits / merges /
  rejects and ratifies at `approve_spec`. The agent grading its own homework is structurally
  impossible: auto-flip (§5) fires only on a **real CI run**, never on the agent's say-so.
- **Determinism guardrail:** extraction is fuzzy (LLM), so reuse the
  `spec-quality-gate-plan.md` §5 posture — every line item must **cite a verbatim PRD span
  re-verified as a substring**; low-confidence items route to a **human-confirm queue**. No
  fabricated test cases.

### 9.5 UI

Line items render under the spec/section: title, expandable steps, category, the AC each
maps to, a status chip (`proposed` / `confirmed`), and a "jump to PRD source" link. Accepted
items become the test plan and seed the `automated:test_id` mappings (§5).

## 10. MCP / agent surface

The `gpm` MCP server (`apps/mcp/server.py`) is the **execution** surface and stays so — it
gets **no** issue-creation tool. New work created here is filed via `bd` (where `c6g`
already lives). The agent doc-classification + AC-extraction step (§2) lands AC in
`in_review` via the API; it never routes straight to `agent_ready`, and `claim_issue`
(`agent.py`, HTTP 423) still gates on `spec_ready ∧ spec_locked`. Auto-flip happens on
ingest, not via an agent tool, so agents never mark their own automated AC met without a
real passing run.

## 11. Phasing / rollout

Each phase ships standalone value; reporting precedes any gate teeth, so we earn trust
before we block. Bead IDs are the `c6g` children.

| Phase | Scope | Beads |
|---|---|---|
| **P1 — Reporting** | `ci_run`/`test_case`/`test_result` + migration; repo CI config (`CIStage`, `required_ci_stages`, `ci_gate_mode`); `POST /api/ci/runs`; reusable GitHub Action | `c6g.1`, `c6g.2`, `c6g.3`, `c6g.9` |
| **P2 — Visibility** | flakiness rollup + failure-history query; PR CI annotations + test-case report UI; Allure report generation + publish in the Action (§8.2) | `c6g.4`, `c6g.8`, `c6g.9` |
| **P3 — Verification** | AC `verification_method` + automated auto-flip; agent doc-classification + AC extraction; **PRD → `test_case_spec` extraction agent** (§9) | `c6g.5`, `c6g.7`, _new bead — file under `c6g`_ |
| **P4 — Enforcement** | `ci_passed` + `release_ci_passed` gate conditions; wire `Release.state → RELEASED`; flip select repos `annotate → block` | `c6g.6` |

## 12. Open decisions (human-owned)

1. **JUnit parsing locus** — parse-in-action (chosen default) vs upload raw artifact +
   server parse. Revisit only if non-JUnit frameworks need first-class support.
2. **HMAC token rotation** — per-repo token lifecycle and storage (reuse the
   `agent_webhook` signing scheme or a dedicated CI secret?).
3. **Release rollup membership** — does (b) consider only issues in a closeable/closed
   state, or all issues with `release_id` set? Affects when a release can ever go green.
4. **Annotate→block governance** — who flips a repo to `block` mode, and is there a
   per-stage override (e.g. `SECURITY_SCAN` always blocks even in annotate mode)?
5. **Allure hosting & retention** (§8.2) — where the generated static site lives (per-repo
   GitHub Pages, build artifact, or a central object-storage bucket), how runs are linked
   from the platform, and how long historical reports are kept.
6. **Test-case-spec ↔ AC cardinality** (§9) — is a `test_case_spec` 1:1 with an
   `AcceptanceCriterion`, or many specs per criterion (the usual case for a criterion needing
   several checks)? Drives whether `acceptance_criterion_id` is the only link or a join table.
7. **Extraction trigger granularity** (§9.4) — re-extract the whole document on every
   revision, or diff-extract only changed sections? Affects cost (model calls) and how
   existing human-confirmed `test_case_spec` rows are preserved across edits.

## 13. Acceptance criteria (feature-level)

- A GitHub Actions run POSTing to `/api/ci/runs` with a per-repo HMAC token persists a
  `ci_run` and one `test_result` per test, deduped to `test_case` on the strict
  `identifier`; a re-POST of the same `(github_run_id, job)` is idempotent.
- A failure-history query returns, per `test_case`, how many times it failed across which
  runs, with the same-commit flaky flag — at both issue and release scope.
- An `automated:<test_id>` acceptance criterion auto-flips to `met` with
  `evidence = github_run_url` when its matching `test_result` passes in the issue-scoped
  run; `manual` criteria are unaffected.
- With `ci_gate_mode = block`, a failed required stage blocks the issue close / `→ RELEASED`
  transition; with `annotate`, the same failure records `ci_status` + a PR annotation but
  allows the transition.
- `release_ci_passed` evaluates the both-rollup (release-scoped run **and** every member
  issue's latest run) and gates `Release.state → RELEASED`.
- The agent extraction step lands acceptance criteria in `in_review` and cannot reach
  `agent_ready` without a human `approve_spec`; `gpm` exposes no issue-creation tool.
- The CI Action publishes an **Allure** HTML report generated from the same JUnit XML it
  POSTs as JSON, linked from the run via `github_run_url`; gating never depends on the
  Allure output (§8.2).
- On PRD upload, the Claude Agent SDK agent emits `test_case_spec` line items in `proposed`,
  each citing a verbatim PRD span re-verified as a substring; items never auto-confirm and
  cannot reach `agent_ready` without a human ratifying at `approve_spec` (§9).
