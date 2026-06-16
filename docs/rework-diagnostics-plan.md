# Rework Diagnostics — Plan

**Status:** Proposed
**Tracker:** `nhi.15` (feature under the Agent Trace & Inspector epic)
**Date:** 2026-06-16

## Problem

An agent (or several) keeps working the **same issue** over and over — repeated
claims, reopens, bounced specs, failed close-gates. We want to answer **"why is this
issue thrashing?"** with evidence, not guesswork.

## The core boundary (Postgres vs Dolt)

The "why" splits cleanly across the two stores — and making that split explicit is
half the point of this feature:

| Diagnostic signal | Answers | Source |
|---|---|---|
| # runs bound to a bead, reopen count, `report_blocker` count | *Is it thrashing, and how often?* | **Postgres** (`run_beads`, telemetry, issue state) |
| Per-attempt outcome, error events, gate-check blockers | *What failed each time?* | **Postgres** (`agent_trace_events`) |
| AC status flipping `met → not_met` across attempts | *Did "done" keep unravelling?* | **Postgres** (`acceptance_criteria`) |
| Same failing action repeated (attempt N vs N-1) | *Is the agent stuck in a loop?* | **Postgres** (run-diff, `nhi.10`) |
| How the spec / ACs **changed between attempts** | *Did the ground move under the agent?* | **Dolt** (`dolt_diff` over snapshot hashes) |

> Honesty note (implementation): `reopen_count` is a **soft** signal derived from the
> Dolt beads activity log (`get_activity_log`), degrading to `0` when Dolt is
> unavailable — so that one column on the otherwise-Postgres detection endpoint is
> Dolt-sourced. And the spec-churn endpoint reports `available:false` (never a
> confident "unchanged") when the two snapshots differ but Dolt can't be queried — so
> a Dolt outage can't misdirect the operator to the Postgres side.

**Rule of thumb:** Postgres answers *"what did the agent do each time"*; Dolt answers
*"how did the spec change between attempts."* Dolt earns its place here only for the
last row — when the cause is spec churn, not a stuck agent.

## Why Dolt (and not branching)

Repeated attempts are **sequential**, not parallel — so branching/merge does not
apply. The relevant Dolt feature is **versioned diff / time-travel**: `spec_transactions`
already records `DOLT_HASHOF('HEAD')` per agent attempt (`spec_snapshot`). Diffing two
snapshot commits with `dolt_diff(snapA, snapB, 'issues')` reveals exactly how the
spec/description/acceptance-criteria mutated between attempt N and attempt M — for
free, full history, no audit table to maintain. That is the one signal telemetry
cannot produce.

## Components

- **`nhi.15.1` Rework detection API** (Postgres). `GET /repos/{o}/{r}/rework` (and per-issue):
  for each bead, attempt count (`run_beads`), distinct agents, reopen count, blocker
  count, last outcome. Flag "rework hotspots" over a threshold. Mostly assembles
  existing data.
- **`nhi.15.2` Attempt diff** (Postgres). Compare two attempts' (runs') event timelines
  to surface the repeated failing action / divergent outcome. Builds on / depends on
  `nhi.10` run-diff; folds in `nhi.8` flake detection ("same task, divergent outcomes").
- **`nhi.15.3` Spec-churn enrichment** (Dolt). `dolt_diff` between the per-attempt
  `spec_snapshot` hashes → a structured "what changed in the spec between attempts"
  payload. The explicit Dolt-boundary piece; reuses `spec_transactions` snapshots.
- **`nhi.15.4` Rework diagnostics UI** (frontend). Per-issue view: attempt timeline
  with outcomes, the repeated-action diff, the spec-churn diff, and the
  `report_blocker` bounce trail (`F13.7`). One screen that says *why*.

## Composition (no duplication)

This feature **composes** existing/scoped work rather than re-implementing it:
- `run_beads` + telemetry (built) → detection + per-attempt timelines.
- `nhi.10` run diff → the attempt-comparison engine.
- `nhi.8` flake detection → divergent-outcome signal.
- `F13.7` spec-bounce metrics + `report_blocker` (built) → the bounce trail.
- `spec_transactions` snapshots (built) → the Dolt diff inputs.

## Acceptance criteria

- Given an issue worked by ≥N runs, the rework view shows attempt count, the per-attempt
  outcomes/errors, and flags it as a hotspot.
- The attempt diff identifies a repeated failing action across attempts (or reports
  divergence) from telemetry alone.
- When the cause is spec churn, the spec-churn panel shows the `dolt_diff` of the
  issue/spec between the two attempts' snapshots.
- The view distinguishes the two root causes — *stuck agent* (Postgres) vs *moving spec*
  (Dolt) — so an operator can tell them apart at a glance.

## Open questions

- Threshold for "rework hotspot" (configurable per repo?).
- Does `nhi.15.2` block on full `nhi.10`, or ship a focused attempt-diff first?
- Requires the issue/spec to be versioned in Dolt with per-attempt snapshots — already
  true via `spec_transactions`; confirm coverage for non-spec issues.
