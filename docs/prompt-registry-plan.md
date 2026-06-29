# Prompt Registry — Design & Plan

Status: **backend core in progress.** Makes the LLM prompts behind each stage (spec scoring
first, then extraction / triage / dedup) **visible, versioned, and project-overridable**.

## 1. Goal

Every LLM stage resolves its prompt through a registry instead of a hardcoded constant.
Resolution precedence (most specific wins):

```
repository (project) override  →  workspace override  →  platform default  →  code default (fallback)
```

A **project (repo) owner can override** the prompt their workspace provides; a workspace
owner sets the workspace default. Edits are **human-only and audited** (each publish is a
new immutable version → the version history *is* the audit trail). Scores/runs stamp the
exact `prompt_key`+`version`+`scope` that produced them (provenance, reproducibility).

## 2. The editable-vs-locked boundary (load-bearing)

Customers tune the **rubric**, never the **output contract**:

- **Editable:** `system_text` (tone/strictness/role) and `user_preamble` (domain context,
  e.g. "fintech — weight security heavily").
- **Locked in code:** the rigid structural tail (the attribute set, the `Return JSON exactly
  shaped as …` contract, the span-citation guardrail, the document body). This protects the
  parser and the determinism guardrails — an edited prompt can change *judgement*, never the
  *shape* the system parses.
- **Advisory only.** Editable prompts may feed **advisory** stages (spec scoring). The
  deterministic contradiction gate must never resolve a blocking prompt from the registry.

## 3. Model — `PromptTemplate`

```
prompt_templates
  id            uuid pk
  key           varchar     # 'spec.scoring' | 'spec.extraction' | 'triage.understand' | ...
  scope_type    varchar     # platform | workspace | repository
  workspace_id  uuid null   # set when scope=workspace
  repository_id uuid null   # set when scope=repository
  version       int         # increments per (key, scope-instance)
  system_text   text
  user_preamble text null
  is_active     bool        # the current published version for this (key, scope-instance)
  note          text null   # change note
  created_by_id uuid -> users
  created_at    timestamptz
  unique (key, scope_type, workspace_id, repository_id, version)
```

Publishing an override deactivates the prior active row for that (key, scope-instance) and
writes a new `version` (immutable history). Code `DEFAULTS[key]` is the always-present
fallback (the system runs before anything is seeded).

## 4. Resolver

`resolve(db, key, repository) -> ResolvedPrompt{system, preamble, key, version, scope}`:
repo-active → workspace-active (via `repository.workspace_id`) → platform-active → code
default (`version=0`, `scope='code'`). Stages call `resolve`, then compose their locked tail.

## 5. Wiring (P-A + P-B + P-C, this pass = spec.scoring)

- `spec_scoring` resolves `spec.scoring`; `system = resolved.system`, user =
  `preamble + <code attribute guide + content + JSON contract>`.
- `SpecQualityScore` gains `prompt_key`, `prompt_version`, `prompt_scope` (provenance).
- Endpoints (human-only, `_require_human`):
  - `GET  /repos/{o}/{r}/prompts/{key}` → effective prompt + which scope + repo/workspace history
  - `PUT  /repos/{o}/{r}/prompts/{key}` → repo **owner** publishes a repository override
  - `GET  /workspaces/{slug}/prompts/{key}` / `PUT …` → workspace **owner** publishes workspace default
  - `DELETE …/{key}` → drop the override at that scope (fall back to the next level up)

## 6. Phasing

| Phase | Scope | Status |
|---|---|---|
| **Core** | model + resolver + wire `spec.scoring` + provenance stamp + repo/workspace override+history endpoints + tests | **in progress** (`prompt-reg` bead) |
| **Next** | route `spec.extraction` / `triage.understand` / dedup through the registry; UI editor (diff vs default, history, restore); prompt-injection validation on `user_preamble` | filed |

## 7. Acceptance (core)

- With no overrides, a stage uses the code default; scores stamp `scope='code', version=0`.
- A repo owner PUT creates a `repository` override (v1, active); `resolve` now returns it and
  scores stamp `scope='repository'`. A workspace override is used only when no repo override
  exists.
- Publishing again increments the version and deactivates the prior; history lists both.
- A non-owner or an agent (`user_type=agent`) gets 403 on PUT (human-only, owner-only).
- The locked JSON contract is never sourced from the registry — editing `system_text`/
  `user_preamble` cannot change the parsed shape.
