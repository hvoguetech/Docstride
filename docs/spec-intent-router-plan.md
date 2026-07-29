# Intent Router — one prompt box, governed dispatch

**Status:** Design. Tracking: atlas #495. Builds on the spec chat (#481), Plan (#428/#458), the coding
agent (#259), tracker MCP + sync (P4 #482 / #412).

**Goal.** One conversational entry point where the user types *anything* and the system figures out
what they mean and routes it to the right engine — spec edit, question, plan, code, tracker,
memory — instead of the user picking a surface (spec chat vs Plan dialog vs coding vs tracker).

**Non-goal / hard boundary.** The router is **not** a general write-capable agent. It **never mutates
atlas or external systems directly.** It classifies + dispatches; each engine keeps its own
governance gate. This preserves the atlas moat (durable, governed, deterministic) — the router adds
*reach*, not *autonomy*.

---

## 1. Shape

```
prompt + context (active doc/repo/session)
        │
        ▼
  ┌─────────────┐   structured {intent, confidence, args, missing[]}
  │ classifier  │   (cheap LLM call — call_llm, JSON out; NOT an agent loop)
  └─────┬───────┘
        │ confidence ≥ τ ?
   yes ─┤                       no → clarify (MCQ, Claude-Code style) → re-route
        ▼
  deterministic dispatch by intent → the engine that already owns that action
        │
        ▼   unified response {intent, engine, result, affordance}
  frontend renders the engine's existing affordance (diff/apply, PlanDialog, run link, …)
```

The **"which engine" decision is deterministic** (a classifier + a switch), not left to a free-form
agent — so routing is predictable, auditable, and can't wander into ungoverned actions.

---

## 2. Intent taxonomy → engine → governance gate

| Intent | Example | Engine (mostly exists) | Gate |
|---|---|---|---|
| `spec_edit` | "add rate-limiting to FR-2" | spec_chat → VM agent → `emit_spec` | **propose→apply** (diff/apply revision) |
| `qa` | "which requirements lack tests?" | VM agent, read-only, no emit | none (read) |
| `plan` | "break this into issues" | `propose_plan` → PlanPanel | **human Create** |
| `code` | "implement #123 / refactor auth" | coding agent dispatch (`/runs/agent`) | coding run → **PR review** |
| `tracker_read` | "what's the linked Linear ticket say?" | tracker MCP (read, P4) | none (read) |
| `tracker_write` | "create a ticket for this" | **deterministic sync (#412)** | human-gated; **never the LLM** |
| `memory` | "remember we always use X" | `propose_memory` (P4) | **human approve** |
| `clarify` | ambiguous / low confidence | MCQ question | — |

Every write-ish intent routes to an engine whose gate is a **human or a deterministic path** — the
router itself only ever reads or *proposes*.

---

## 3. Classification

- A cheap structured `call_llm` (JSON: `{intent, confidence, args, missing}`), grounded with the
  active context (doc title, repo, whether an issue/tracker is connected). Deterministic, logged as
  a route-decision event (auditable).
- **Confidence gate:** below τ → return a `clarify` MCQ ("Did you mean edit the spec, or plan issues
  from it?") rather than guess. Reuses the MCQ clarifying-questions pattern.
- **DECISION UPDATE (2026-07-29): move to agent-native routing.** The classifier (P1, shipped +
  live) stays as the interim/Builder path, but the chosen direction is **agent-native**: one VM agent
  with the full *proposal* toolset (`emit_spec` + `propose_plan` + reads) that SELF-ROUTES — edit /
  plan / answer is the model's call — with governance preserved by the read-only ceiling + the
  proposal→apply/human gates (not by an upstream classifier). Rationale: with a strong model, self-
  routing handles compound/novel prompts better than a single-label classifier, and our engines are
  already agent-native. **Sequencing:** validate the now-live VM path (grounded spec turn in prod)
  BEFORE retiring the classifier — agent-native routing builds on that same VM agent.

---

## 4. Missing-prerequisite handling

Some intents need a target that may be absent — the router detects it (`missing[]`) and routes to the
prerequisite or asks, instead of failing:
- `code` with no issue → route to `plan` first ("let's break this into issues"), then code from one.
- `tracker_*` with no connected tracker → prompt to connect (or say it's unavailable).
- `spec_edit` on a repo-less doc → offer "Attach to a project" (existing path) first.

---

## 5. Reuse, not rebuild

The router is a thin orchestration/UX layer; the engines exist or are in flight:
- `spec_edit` / `qa` → `spec_chat.reply()` (#481, built).
- `plan` → `propose_plan` / PlanPanel (built).
- `code` → the coding agent dispatch (`/runs/agent`, coding_delegation).
- `tracker` → tracker MCP read (P4) + deterministic sync write (#412).
- `memory` → `propose_memory` (P4).
Frontend reuses each engine's affordance (diff/apply, PlanDialog, run link) keyed on the returned
`intent`, so there's little new UI.

---

## 6. Governance invariant

The router **reads or proposes; it never applies.** Concretely:
- No write MCP tools in any router-invoked agent (same read-only ceiling as the spec agent, #489/#392).
- Every mutation goes through an existing gate: revision apply, PlanDialog Create, coding-run PR
  review, deterministic tracker sync, human memory approval.
- The route decision + every dispatched action is logged (auditable), per the telemetry pipeline.

If we ever want true one-shot execution ("just do it"), that's a *separate, explicit* opt-in with its
own approval model — not the default router behavior.

---

## 7. Rollout

1. **P1 — classify + 3 read/propose intents:** `spec_edit`, `qa`, `plan`. All propose-only; lowest
   risk; proves the classifier + dispatch + clarify loop. (All three engines exist.)
2. **P2 — `code`:** dispatch to the coding agent (needs an issue → plan-first when missing). PR-gated.
3. **P3 — `tracker` + `memory`:** read via MCP; writes via deterministic sync / human approval (P4).
4. Behind a flag; ships after the spec VM path (#477) is validated live.

---

## 8. Open questions

- Entry point: augment the Builder spec chat, or a distinct workspace-level "assistant" box? (Spec
  chat is doc-scoped; a router may want workspace scope for `code`/`tracker`.)
- Classifier model/cost + caching of the route decision within a session.
- How aggressively to auto-route vs confirm — default to confirm on any write-ish intent?
- Multi-intent prompts ("edit the spec AND plan it") — split into a short plan of steps, or handle
  one and suggest the next?
