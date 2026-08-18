# Configurability Backlog → file to gpm MCP

**Source:** codebase configurability audit (141 candidates across gates/policy/RBAC, agent/context, limits/TTLs, integrations/storage/branding/auth, settings model).
**Target repo:** `marut/atlas`
**Provenance:** file via the gpm MCP server while authenticated with the agent key → all land as `created_via = "agent"`.

## How to file (once gpm MCP is connected)

For each issue below, call the gpm `create_issue` (or `create_task`) tool with:

- `owner: "marut"`, `repo: "atlas"`
- `title`, `body` (the markdown block under each issue)
- `priority` — product levels are `CRITICAL | HIGH | NORMAL | LOW` (mapping: **P0 → CRITICAL**, **P1 → HIGH**, **P2 → NORMAL**)
- `type` — `feature` (or `chore` where noted)
- `labels` — listed per issue; **create the label in the repo first if it doesn't exist** (the MCP resolves label name→id and will skip/err on unknown names)

Priority mapping used below: **P0 → CRITICAL**, **P1 → HIGH**, **P2 → NORMAL**.

---

## 1. Restrict login to an allowlist of domains

- **priority:** CRITICAL (P0)
- **type:** feature
- **labels:** `configurability`, `security`, `auth`

**Body:**

> **Problem.** Any Google Workspace `hd` (hosted) domain can currently authenticate — there is no allowlist. In a multi-tenant deployment this is a tenancy-isolation / security hole: a user from any org can log in.
>
> **Current state.** The Google OAuth callback accepts any hosted-domain account and only rejects consumer (non-`hd`) accounts. No domain whitelist exists. (Google OAuth handler under `apps/api/app/auth/`.)
>
> **Proposed.** Add a system/super-admin **allowed login-domains** list (env var, optionally surfaced in a super-admin settings page). Reject login when the email domain is not in the allowlist.
>
> **Acceptance criteria.**
> - `ALLOWED_LOGIN_DOMAINS` env var (comma-separated) is read at auth time.
> - Login from a domain not in the list → `403` with a clear message.
> - Empty/unset list preserves current behavior (no regression) — OR document a default-deny choice explicitly.
> - Rejected logins write an audit event (actor email + reason).
>
> _Why:_ highest-leverage security/tenancy fix; small surface.

---

## 2. Configurable RBAC roles & permission matrix

- **priority:** CRITICAL (P0)
- **type:** feature
- **labels:** `configurability`, `rbac`, `security`

**Body:**

> **Problem.** The five roles (`owner`, `admin`, `member`, `viewer`, `agent`) and their permission matrix are hardcoded. Orgs with a different governance model can't add/remove roles or re-scope permissions. This is the most common enterprise ask and is foundational — spec-approval, AC-waiver, and other gates all reference roles.
>
> **Current state.** Fixed role set + default policy matrix in `apps/api/app/rbac/enforcer.py` (Casbin).
>
> **Proposed.** Make roles + permissions **workspace-configurable**. Seed the default workspace policy from the current 5-role matrix. Add guardrails.
>
> **Acceptance criteria.**
> - Roles + permissions stored per workspace; resolver falls back to the current matrix as the default.
> - New workspaces seed the existing 5 roles/permissions (no behavior change by default).
> - Guardrails: cannot remove the **last owner**; a permission edit cannot strip the editor's own ability to manage permissions; cannot lock out all admins.
> - Role/permission changes write an audit event (actor + before/after).
>
> _Why:_ unblocks enterprise governance; foundational for every role-gated feature.

---

## 3. Workspace-configurable issue/spec taxonomies & defaults

- **priority:** HIGH (P1)
- **type:** feature
- **labels:** `configurability`, `workflow`

**Body:**

> **Problem.** Core workflow vocabularies and defaults are baked in: issue statuses, issue types, priority levels, default project board columns, spec readiness states, and the default new-issue priority/type. Teams with non-default workflows can't adapt the tool.
>
> **Current state.**
> - Statuses: `open, in_progress, closed, blocked`
> - Types: `task, bug, feature, epic, chore`
> - Priorities: `CRITICAL, HIGH, NORMAL, LOW`
> - Default board columns: `["To Do", "In Progress", "Done"]`
> - Spec readiness: fixed state machine (`draft → in_review → agent_ready → …`)
> - New-issue defaults: status `open`, priority `NORMAL`, type `task`
>
> **Proposed.** Expose these as **workspace settings**, stored as **ordered lists with stable internal keys** (so renaming a display label never breaks references or migrations). Defaults configurable per workspace.
>
> **Acceptance criteria.**
> - Workspace settings for statuses / types / priorities / board columns / readiness states.
> - Each taxonomy item has a stable internal key + editable display label.
> - New projects use the configured default columns; new issues use the configured default priority/type.
> - Existing data and references remain valid after a label rename.
>
> _Why:_ the most frequently requested customization for any PM tool — biggest adoption unlock.

---

## 4. Gate waiver / bypass with audit reason

- **priority:** HIGH (P1)
- **type:** feature
- **labels:** `configurability`, `gates`, `audit`

**Body:**

> **Problem.** There is **no escape hatch** to close an issue when not all acceptance criteria are met. A `force` flag exists only on release **ship**, not on issue close. Today this forces code edits / DB hacks (tech-debt closes, approved exceptions).
>
> **Current state.** `gate_checker` baseline invariant requires `all_acceptance_criteria_met` for `closed`/`completed`; no waiver path on issue close.
>
> **Proposed.** Add a **maintainer-only waiver** to close an issue without all ACs met, requiring a reason. The waiver writes an audit event (actor + reason) via the existing activity-log. Whether waivers are permitted is itself configurable (repo → workspace).
>
> **Acceptance criteria.**
> - Waiver requires a non-empty reason and an authorized role (maintainer/owner or configured permission).
> - Closing via waiver records an audit event with actor + reason, visible in the issue timeline.
> - Default policy still enforces the gate unless explicitly waived.
> - A workspace switch can forbid waivers entirely.
>
> _Why:_ removes a daily operational blocker without weakening the default guarantee.

---

## 5. Move JWT token lifetimes to bounded config

- **priority:** HIGH (P1)
- **type:** chore
- **labels:** `configurability`, `security`, `auth`

**Body:**

> **Problem.** Token lifetimes are hardcoded and unusually long: **access token = 8 days**, **refresh token = 30 days**. This is a concrete compliance/security liability (some regimes mandate ≤ 7–14 days).
>
> **Current state.** `apps/api/app/core/config.py`: `ACCESS_TOKEN_EXPIRE_MINUTES = 11520` (8d), `REFRESH_TOKEN_EXPIRE_MINUTES = 43200` (30d).
>
> **Proposed.** Expose both as env vars with **server-side min/max bounds**; validate that access ≤ refresh at startup.
>
> **Acceptance criteria.**
> - `ACCESS_TOKEN_EXPIRE_MINUTES` / `REFRESH_TOKEN_EXPIRE_MINUTES` read from env with documented defaults.
> - Startup rejects a misconfiguration (e.g., access > refresh, or values outside a sane floor/ceiling).
> - Defaults tightened to a reasonable baseline and documented.
>
> _Why:_ immediate, low-effort compliance/security win.

---

## Appendix — remaining audit candidates (not in the Top 5)

File later as needed. Grouped by scope; priority in brackets.

### System / deployment (env or super-admin)
- [P1] Consumer Google-account policy (currently always rejected) — allow specific personal domains.
- [P1] SMTP / email integration (not implemented) — sender, creds, server; needed for email notifications.
- [P1] Default storage driver (`local`) — prod should default to cloud.
- [P1] Per-workspace/user rate limits (currently global `1000/min` authenticated).
- [P2] White-label product name/logo (currently `Ramanaos`).
- [P2] Misc timeouts/TTLs: MCP HTTP 30s / upload 120s, OAuth state 600s, JWKS 10s, token exchange 15s, DB pool recycle 3600s, S3 presign upload 3600s / download 300s, payload preview 2000 chars, SSE keepalive 15s, run-diff lookahead 8, auto-checksum 25MB.
- [P2] KG dedup/conflict (#629): enable flags (`SEMANTICA_DEDUP_ENABLED` / `SEMANTICA_CONFLICT_ENABLED`), adjudication model (`OPENAI_EXTRACT_MODEL`, already env), LLM cost caps (`_BATCH`, adjudication `Semaphore(6)`, `_MAX_CANDIDATES`, block-size skip `>40`), conflict-scan beat cadence (cf. `SEMANTICA_RECONCILE_INTERVAL_SECS`).

### Workspace (owner)
- [P1] Baseline spec invariants (`BASELINE_CONDITIONS`) — which apply at `closed` vs `completed`.
- [P1] CI stage taxonomy (`CI_STAGES`) — custom stage names.
- [P1] Spec readiness states + transitions — custom approval stages / skip review.
- [P1] Human-only gates (spec approve/request-changes & AC waive) — high-trust override or require 2nd human; **default must stay human-only**.
- [P1] AC bar (≥1 AC per section before approval) — docs-only specs or higher threshold.
- [P1] Context-assembly default budget (6000 tokens; cap 200000).
- [P1] Agent-webhook dispatch timeouts (single 10s, batch 15s; notification 5s).
- [P1] Working-state TTL (7 days); test-result retention (90 days).
- [P1] Repo defaults (visibility `PRIVATE`, default branch `main`).
- [P2] AC status / verification-method / context-type taxonomies & defaults.
- [P2] Context scoring + chunking tunables (freshness curve, authority weights, chunk target 220/max 320/overlap 20, candidate cap 2000).
- [P2] Stuck-agent lock TTL (4h); label color / artifact kind / dependency-type defaults.
- [P1] KG quality & governance policy (#629): dedup suggestion **confidence floor** (0.6), candidate **recall** (Jaccard 0.5 / acronym + containment toggles), `min_docs` evidence floor (2), **confidence-scoring bands** (suggested / needs-review / high, for LLM edges *and* terms), **conflict sensitivity**, and **who-may-confirm-a-merge** role. Guardrail: merges & conflict-resolution stay **human-applied** — confidence gates visibility/ordering, **never auto-apply** ([[accountability-sits-with-humans]]).

### Repository (maintainer)
- [P1] `CLOSE_STATES` (`{closed, completed}`) — which terminal states trigger spec invariants.
- [P1] Engineer-gated spec-approval roles (allow QA lead / release manager).
- [P1] Spec-claim gate strictness (every linked spec `agent_ready` AND locked).
- [P1] Release-readiness gate (all issues closed to ship) — partial releases or stricter.
- [P1] Release `force` policy (escalate to workspace; forbid or require owner sign-off).
- [P2] Spec lock policy (mandatory at `agent_ready`); issue lock / re-claim / auto-reopen behavior.
- [P2] Evidence requirement for met + waived ACs; activity-log/related-issues context limits; spec diff truncation (300 lines).
- [P2] Per-repo override of the workspace KG dedup/conflict thresholds (#629) — a noisy repo raises its own confidence floor without changing the workspace default.

### Already configurable (do NOT rebuild)
CI gate mode (workspace + per-repo override), required CI stages per repo, transition gates (data-driven per repo), Slack/agent webhooks + notifications toggle, BYO S3, storage driver/CORS/base-URLs (env), context `budget_tokens`, `model_prices` table, automation rule AND/OR (`match_mode`), pagination/rework thresholds, rate limits (env).

---

## Delivery note
Use a single typed settings layer per scope with one resolver: **repo → workspace → system default** (reuse the proven `ci_gate_mode` pattern — don't invent per-knob fallbacks). Store taxonomies as ordered lists with stable internal keys. Every policy-relaxing change (waiver, force, gate disable, agent-trust) must write an audit event with **actor + reason**.
