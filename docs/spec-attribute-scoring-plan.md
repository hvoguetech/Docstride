# Spec Attribute Scoring — Design & Plan

Status: **P1 in progress.** Companion to `spec-quality-gate-plan.md` (deterministic
cross-doc contradiction gate) and `domain-reasoning-engine-plan.md` (domain adequacy).
Under the Context Supply Chain epic (`cxo`).

## 1. Problem / Goal

We want a fast, **advisory** read on *how good a single spec is* — scored per attribute
by an LLM — surfaced to the human who approves it and refreshed as the spec changes. This
is **not** the contradiction gate (deterministic, blocking, cross-document) and **not** the
reasoning engine (domain adequacy). It is a lightweight per-document quality signal.

**Goal:** for each spec document revision, score a fixed set of quality attributes (0–100
each) with a one-line rationale and a cited span, store them revision-anchored, and show
them on the document page and in the `approve_spec` response.

## 2. Determinism boundary (why advisory)

LLM scores are fuzzy. Per `accountability-sits-with-humans`, **fuzzy output never gates**:

> The score **informs** the human approver. It never blocks `agent_ready` / close.
> The deterministic contradiction gate (`spec-quality-gate-plan.md`) is what blocks.

This keeps the hard path deterministic and the human in the loop. A repo *may* later opt
into a soft threshold (annotate/block, like CI gate modes) — explicitly out of P1.

## 3. Attributes (v1)

Six, each scored 0–100 with a rationale + cited span:

| Attribute | Question the LLM answers |
|---|---|
| `clarity` | Is each requirement unambiguous and precisely worded? |
| `completeness` | Are inputs, outputs, edge cases, and error paths specified? |
| `testability` | Can each requirement be turned into a concrete pass/fail test? |
| `ac_coverage` | Does every stated behaviour have a matching acceptance criterion? |
| `scope_boundedness` | Is in-scope vs out-of-scope explicit (no open-ended scope)? |
| `dependency_explicitness` | Are external events/services/contracts named, not implied? |

Aggregate = unweighted mean (shown alongside the per-attribute breakdown).

## 4. Architecture — reuse the spec-extraction seams

Mirrors `spec_extraction.py` exactly (same LLM boundary, same background trigger, same
determinism guardrail), so it's one more pass over the prose, not new infrastructure.

| Concern | Reused seam |
|---|---|
| LLM call | `services/llm.call_llm(system, user)` (Anthropic; gated `SPEC_EXTRACTION_ENABLED` + `ANTHROPIC_API_KEY`) + new `SPEC_SCORING_ENABLED` toggle |
| Background trigger | `asyncio.to_thread(run_scoring_for_document, id)` from the same 3 doc choke points as extraction (`documents.py` create / create-existing-rev / revise) — fire-and-forget, fails open |
| On-demand | `POST /repos/{o}/{r}/documents/{id}/quality-score` (runs synchronously, returns scores) |
| Storage | new `SpecQualityScore` table, registered for `create_all` (matches `linked_commits`/`linked_prs` — no alembic migration; prod builds it on boot) |
| Determinism guardrail | each attribute cites a verbatim span re-verified as a substring (same `_span_verified` idea); unverifiable rationale is kept but flagged `span_verified=false` |

### `SpecQualityScore` (one row per attribute per revision)

```
spec_quality_scores
  id              uuid pk
  document_id     -> documents (cascade)        index
  revision_id     -> document_revisions          index   # revision-anchored, comparable over time
  repository_id   -> repositories (cascade)      index   # scope
  attribute       varchar(40)    # clarity | completeness | testability | ...
  score           integer        # 0..100
  rationale       text
  evidence_span   text null
  span_verified   boolean default false
  model           varchar(100)
  scored_at       timestamptz default now()
  unique (revision_id, attribute)   # idempotent: re-scoring a revision upserts
```

Reads return the **latest revision's** scores. History is retained (revision-anchored) for
"did quality improve across revisions?" later.

## 5. Flow

```
revision created ──▶ _schedule_spec_scoring ──▶ asyncio.to_thread(run_scoring_for_document)
                                                   │ own session, fails open
                                                   ▼
                         llm.call_llm(system, "<title>\n<content>") ─▶ JSON {attribute: {score, rationale, span}}
                                                   │ parse (tolerant), clamp 0..100, verify span
                                                   ▼
                         upsert SpecQualityScore rows for (revision, attribute)  ─▶ commit
```

`approve_spec` response and the document page read the latest scores (advisory banner). No
gate, no transition coupling.

## 6. Phasing

| Phase | Scope | Status |
|---|---|---|
| **P1** | `SpecQualityScore` model + `spec_scoring` service + background trigger + on-demand endpoint + read endpoint + tests | **in progress** (`spec-attr-score` bead) |
| **P1.5** | Document-page UI panel (per-attribute bars + aggregate + rationale); banner in approve flow | next |
| **P2** | Lifecycle-as-config: spec trigger events + stage rules/gates on the existing `automation_engine` (Planning→Review→dev→testing→PR→release) | next bead |
| **P3** | Optional soft threshold gate (per-repo annotate/block) — only after false-positive rate is known | deferred |

## 7. Acceptance criteria (P1)

- Creating/revising a spec document schedules a background scoring run that, with the LLM
  enabled, persists one `SpecQualityScore` row per attribute for the current revision.
- `POST …/documents/{id}/quality-score` runs synchronously and returns the per-attribute
  scores + aggregate; `GET …/documents/{id}/quality-scores` returns the latest revision's.
- Re-scoring the same revision **upserts** (no duplicate rows); scores are revision-anchored.
- With the LLM disabled (no key / `SPEC_SCORING_ENABLED=false`), scoring **no-ops** and the
  request path is unaffected (fails open).
- Scores are **advisory**: no readiness transition or close gate consults them in P1.
