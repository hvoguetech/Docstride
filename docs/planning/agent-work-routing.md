# Agent work-routing & spec normalization — design & phased plan

> Status: planning · Owner: platform · Source: design discussion (2026-06).
> Interim local copy — to be uploaded to the GPM product (`marut/atlas`) as a
> planning document + tracking epic once the agent API key/MCP auth is working.

## Problem
Issue `status` is a hardcoded enum (`open | in_progress | closed | blocked`). We want
(a) richer workflow states, (b) criteria by which a Claude Code agent/subagent can pick up
work from a list, and (c) the ability to modify the workflow over time. Separately, every
company writes specs in a different format, but agent execution + gates need a consistent,
machine-readable contract.

## Guiding principle
**Stable internals, flexible externals.** One stable internal representation (categories, a
canonical spec contract); the external surface (status names, company spec formats) varies on
top. **Never let configuration reach the safety invariants.**

## Decisions
1. **Category-stable states.** Custom status names map to a FIXED set of categories
   (`todo | in_progress | blocked | review | done`). All logic (fleet counts, "is it closed?",
   metrics, gates) keys off **category**, never the literal name. **Defer the configurable
   workflow engine** until ≥2 genuinely different workflows exist (avoid the Jira-engine
   over-engineering trap). For now: extend the fixed set + add a `category` field.
2. **Agent pickup = a human-gated policy/query layer, NOT workflow states.** Eligibility = a
   saved filter/predicate over (category + open-dependencies=0 + spec approved/`agent_ready` +
   labels + priority + not-locked), evaluated when building the ready queue. Per-subagent
   routing = different saved filters over the SAME list (bug-fixer: `type=bug + has-repro`;
   test-writer: `label=needs-tests`). Keep the predicate small, over indexed fields (no
   Turing-complete DSL).
3. **Step-by-step execution = decomposition + gates on OUTCOMES + events.** Primitives already
   exist: `SpecSection` (`not_started → in_progress → implemented → reviewed`) +
   `AcceptanceCriterion` (`not_met → met-with-evidence`) are the step unit; the close gate
   (all ACs met-with-evidence) enforces completeness; the `blocks` dependency graph + ready
   queue (`issue_graph.get_ready_issues`) enforce ordering; `event_bus`/`automation_engine`
   fire on transitions to trigger next-step/pickup. **Enforce checkpoints (outcomes), NOT the
   exact path** — rigid per-step state machines are brittle with LLM agents. Let the agent plan
   its own micro-steps.
4. **Runtime safeguards (harden what exists):**
   - **Claim-time:** atomic claim+lock; re-validate eligibility AT claim, not just at list.
   - **Staleness:** use existing `AgentRun.spec_revision_id` vs `Document.current_revision_id`;
     detect mid-run; measure churn/materiality; close gate already refuses stale closes;
     re-check reopened dependencies / superseded context.
   - **Attempt-cap / poison tasks:** use existing `attempt_count`/`reopen_count`/`is_hotspot`
     (rework.py); after N failed attempts stop auto-offering and **escalate to a human**
     (`needs_rework` / "stuck"); add backoff; categorize failure (spec-inadequate →
     `needs_rework` via `report_blocker` vs transient vs wrong-profile).
   - **Lease/orphan reclaim:** a "running" `AgentRun` with no recent telemetry past a timeout =
     crashed agent; auto-release its lock.
   - **Feedback loop:** attempt/churn/hotspot signals ARE the decomposition-quality telemetry;
     feed back to re-decompose.
5. **Decomposition quality (highest-leverage).** Garbage-in prevention. Good units: right-sized
   (one agent run/context window), crisp **evidence-checkable** acceptance criteria, correct
   dependency edges, self-contained context (`assemble_context`), clean boundaries (safe
   parallelism). Invest in: agent-assisted decomposition with human approval (agents draft,
   humans release → `agent_ready`); a decomposition-readiness checklist before agent-eligible;
   templates/playbooks per work type; the rework feedback loop.
6. **Spec normalization (per-company formats).** Standardize the **contract** (`SpecSection` +
   `AcceptanceCriterion` + deps), NOT the company's format. Bridge any format → contract with an
   LLM-assisted **extraction** step, **human-approved** (`agent_ready`). Capture company
   conventions as **structured per-tenant config** — a "spec profile" (template, required
   fields, definition-of-done defaults, terminology/glossary, company gates) — **NOT** per-customer
   prompt edits. The system prompt stays generic and is **rendered from** the profile; tenant
   specifics injected as structured context. Two authoring modes targeting the same contract:
   structured template/form (deterministic) and free-form + LLM extraction (flexible). Typed
   custom-field escape hatch (precedent: `SupportCustomFieldDef`). New quality lever = **human
   edit-rate on extracted contracts**.

## Invariants (non-negotiable, NOT user-configurable)
- Human-accountability gates (`approve_spec → agent_ready`, request-changes, verify,
  supersede/deprecate) stay human-only. **Agents execute; humans release.**
- The close gate (all ACs met-with-evidence) and human-release gates are anchored to
  **category** and cannot be removed by workflow/profile config.
- Spec content is untrusted input (prompt-injection surface); treat as data.

## Phases
- **Phase 1 (now):** add `category` + the few states we need; expose agent-pickup as a saved
  filter; implement claim-time re-check, staleness check, attempt-cap → human escalation,
  lease/orphan reclaim; decomposition-readiness checklist. **Sweep ALL `status==`/`state==`
  call sites to category-based checks (all-or-nothing migration).**
- **Phase 2:** data-driven states per workspace (configurable list/order/categories) with a
  seeded default == today.
- **Phase 3:** configurable transitions + guards + actor policies (workflow editor UI).
- **Phase 4:** LLM extraction + per-tenant spec profiles + two authoring modes.

## Risks / pitfalls
- Building the workflow engine before real variance (YAGNI).
- Making the safety boundary configurable (a misconfig could let an agent self-promote work /
  skip the AC gate).
- Policy-engine sprawl (resist a rule DSL).
- Claim races, poison-task thrash loops, staleness, held-forever locks, queue starvation.
- Half-done category migration (worse than none).
- Extraction unreliability (human approval is the backstop; measure edit-rate).
- Sequencing: prove the simple agent loop in prod BEFORE adding this sophistication.

## Sequencing recommendation
Prove the basic loop (one fixed workflow, human-gated "ready for agent", agent picks up +
reports to fleet) in production first; let real usage reveal the states/criteria actually
needed; then generalize. Pursue as a policy/query layer with category-stable states; defer the
editable workflow engine; never let config reach the human-accountability or close gates.

## Phase 1 tracking checklist (for the GPM epic)
- [ ] Add a `category` field for issue status (`todo/in_progress/blocked/review/done`); migrate ALL `status==`/`state==` call sites to category checks (all-or-nothing).
- [ ] Add the few new statuses actually needed.
- [ ] Expose agent-pickup as a saved filter/policy (category + open-deps=0 + spec `agent_ready` + labels + priority + not-locked); per-subagent = different filters.
- [ ] Claim-time: atomic claim+lock + re-validate eligibility at claim.
- [ ] Staleness: `spec_revision_id` check mid-run + churn/materiality; re-check reopened deps.
- [ ] Attempt-cap → human escalation (`needs_rework`/stuck) + backoff + failure categorization.
- [ ] Lease/orphan reclaim for crashed agents (stale running `AgentRun` → release lock).
- [ ] Decomposition-readiness checklist before an issue is agent-eligible.
