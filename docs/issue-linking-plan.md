# Repo-Agnostic Issue Linking — Plan

**Status:** Proposed
**Owner:** Marut
**Tracker:** TBD (epic)
**Date:** 2026-07-01

---

## 1. Problem

Commit/PR → issue linking today assumes **one project ↔ one GitHub repo**:

- `Repository` (a platform project) carries `github_owner` / `github_repo` — a single repo.
- The webhook matches an inbound `push`/`pull_request` to that one project by
  `github_owner`+`github_repo`, then resolves bare `#N` references **within that repo's
  issues**.

Two things break:

1. **A project's work spans multiple repos.** A feature may touch a frontend repo, a
   backend repo, and an infra repo. A 1:1 project↔repo binding can't express that, so
   commits in the "other" repos never link.
2. **Bare `#N` is ambiguous.** Issue numbers are unique only *within* a repo. A commit in
   repo B saying `#42` cannot be safely resolved to the right issue — `#42` means something
   different in every repo.

**Goal:** link commits/PRs to issues via a **globally-unique reference carried in the
commit itself**, resolved **repo-agnostically**, scoped/authorized to the installation's
workspace, and **independent of any project↔repo binding**.

### Why not just fix the 1:1 binding to N repos?

Allowing many repos per project helps, but on its own it doesn't remove the ambiguity of
bare `#N` across repos, and it still forces every source repo to be pre-registered against
a project. The durable fix is to make the **reference** unambiguous, so linking works for
any repo the App can see — registered or not.

---

## 2. Key insight: the identifier, not the plumbing

The installation already receives webhooks from **every repo the App is installed on**
(the App has "All repositories" access), so the delivery side is not the limiter. The
limiter is the **reference token**. For repo-agnostic linking it must be globally
unambiguous. Two accepted forms:

1. **Fully-qualified platform ref** — `owner/project#N` (GitHub's own cross-repo syntax,
   but pointing at the *platform project*, not a GitHub repo). E.g. `marut/atlas#42`.
   Human-readable, no new scheme.
2. **Bead / issue global id** — e.g. `atlas-s25.3`, which the agent already holds (it
   claimed the issue by that id).

**Bare `#N` remains a fallback** — resolved only when the source repo maps to exactly one
project (the single-repo convenience case, and casual human commits).

---

## 3. Two linking paths (keep both)

| Path | Who | Mechanism | Repo-agnostic today? |
|---|---|---|---|
| **Explicit (MCP)** | Agents | `mcp__gpm__link_commit` / `link_pull_request` with the issue id | **Yes** — already works |
| **Passive (webhook)** | Humans + agents | parse the reference from commit message / PR title+body | No — `#N` is repo-scoped (this plan fixes it) |

The explicit MCP path is the primary agent mechanism and needs no change. This plan
upgrades the **passive webhook path** to parse qualified references and resolve them
repo-agnostically — the safety net that also covers human commits and agents that don't
call MCP.

---

## 4. Resolution & authorization

For an inbound webhook (`push` / `pull_request`) from **any** installed repo:

1. Identify the **installation** (already on the payload) → its **workspace**.
2. Parse references from the text (commit messages; PR title + body):
   - qualified `owner/project#N`,
   - bead/global id,
   - bare `#N` (fallback).
3. For each reference, resolve the target **issue**:
   - qualified/global → look up the issue directly;
   - bare `#N` → only if exactly one project in the workspace is bound to the source repo.
4. **Authorize:** the resolved issue's project MUST belong to the installation's workspace.
   This prevents a commit in one tenant's repo from linking to another tenant's issue.
5. Idempotently create the `LinkedCommit` / `LinkedPullRequest` row + activity event.
   Link-only — never auto-close (accountability stays with humans).

---

## 5. Decouple the project↔repo binding

`Repository.github_owner` / `github_repo` is **demoted from "the link" to "a convenience"**:

- It's still useful for the PR/branch picker on the issue page and for the agent clone URL.
- It should become **many** (a project may relate to several repos), or at least stop being
  a precondition for linking.
- Commit/PR linking no longer depends on it — resolution is by the qualified reference,
  scoped to the workspace.

---

## 6. Commit convention (the burden this shifts)

Linking now depends on the **reference being present** in the commit/PR text:

- **Agents:** bake the qualified id into the commit-message template when they claim an
  issue (they already know the id from `claim_issue`). Also encourage the explicit MCP
  link as belt-and-suspenders.
- **Humans:** keep bare `#N` working for the single-repo case so casual commits still link;
  document the `owner/project#N` form for cross-repo work.

Honest caveat: humans are the leak — a human commit in a non-bound repo with no qualified
ref won't link. That's acceptable; the fallback + convention cover the common cases.

---

## 7. Phased plan

- **Phase 0 — reference parser:** a pure function that extracts qualified refs
  (`owner/project#N`), bead/global ids, and bare `#N` from text. Unit-tested, no I/O.
- **Phase 1 — resolver + auth:** resolve parsed refs to issues, scoped to the
  installation's workspace; bare `#N` only for a uniquely-bound source repo. Reuses
  `issue_ref_linker`.
- **Phase 2 — webhook wiring:** the `push`/`pull_request` handlers use the resolver
  regardless of whether the source repo is bound; record source-repo metadata on the link.
- **Phase 3 — many-repos + convenience:** allow a project to relate to multiple repos
  (PR picker / clone), demote the 1:1 binding.
- **Phase 4 — agent commit template:** stamp the qualified id into agent commit messages;
  document the human convention.

---

## 8. Open questions

1. **Canonical reference form** — standardize on `owner/project#N`, the bead id, or accept
   both? (Leaning: accept both; emit `owner/project#N` in agent templates.)
2. **Source-repo metadata** — record which GitHub repo a linked commit/PR came from on the
   `LinkedCommit`/`LinkedPullRequest` row (we already store `commit_url`; add explicit
   `source_owner`/`source_repo`?).
3. **Bare `#N` policy** — keep the single-repo fallback, or require qualified refs
   everywhere for consistency?
4. **Cross-workspace safety** — confirm the installation→workspace scoping is the right
   authorization boundary (vs per-project).
5. **Beads vs platform Issue ids** — which global id do agents already carry, and does it
   map cleanly to the platform `Issue`? (Alignment with `external_ref`.)
