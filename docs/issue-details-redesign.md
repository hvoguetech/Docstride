# Issue Details, redesigned

**The one rule:** the page must answer *who is on the hook right now, for what, and what unblocks
the next person* — without anyone interpreting it, and without anyone maintaining it by hand.

This is the issue page (`/{owner}/{repo}/issues/{n}`) since 2026-11-02; it was first built beside
the classic page as `/v2` for comparison, then made final — the classic page, its "Latest changes"
banner and the gstack "Sprint lifecycle" rail were removed (`/v2` redirects). Decisions (2026-11-01):
the stage rail replaces the gstack rail; one **accountable person** (no separate reviewer).

## 1. Everything whose-turn-it-is is derived, server-side

`GET /repos/{owner}/{repo}/issues/{n}/next` (`services/issue_next.py`) computes, from state that
already exists (spec readiness, routing, the claim lock, board status, open questions, the hand-off,
the close gate, subtasks):

| Part | What it is |
|---|---|
| `stage` | Spec → Ready → Routed → Building → Waiting → Hand-off → Done, with the current stage's **owner** |
| `ledger` | the to-do list, **you first**: each line tagged `you` / a named person / an agent / nobody yet, with only the actions that owner can take |
| `done` | the close gate made visible: acceptance criteria (with evidence), PR linked, no open questions, spec not drifted, inputs not outdated, configured gates — each with who resolves it |
| `people` | the accountable person, the agent (routed / claimed, key expiry), the claim holder, agents the issue can be routed to |

Agents read the same thing through the MCP tool `get_issue_next`, so an agent asking "is the next
move mine?" sees exactly what the person sees. No migration: owner = the human assignee (else the
author, else the repo owner); the agent = the routed (agent) assignee or the claim holder.

### Stages and owners

| Stage | Meaning | Owner |
|---|---|---|
| Spec | a linked spec isn't approved and locked — agents can't claim | accountable person |
| Ready | nobody routed, nobody claimed | nobody yet (pick up / route / leave in queue) |
| Routed | an agent is assigned and reserved, hasn't claimed | the agent |
| Building | claimed, in progress | the claim holder |
| Waiting | an open question to a person, blocked, or stuck (no update 30 min) | the named person |
| Hand-off | dev done, waiting for review | accountable person |
| Done | closed | — |

A **parent** split into subtasks takes its stage from the team (any subtask waiting on a person →
Waiting; any building → Building; all handed off → Hand-off), and its ledger is one actionable line
per subtask ("agent-web is waiting on you — #21 → Open #21"). A parent is never offered "Pick up".

### Ledger actions

| Owner | Line | Actions |
|---|---|---|
| you / person | an agent is waiting on you | answer inline (options or free text) |
| you / person | handed off — review and close | **Review & close** (enabled only when the definition of done holds), **Send back** (reason → status back to in-progress + a question the agent must answer) |
| you / person | blocked (spec inadequate) | Open spec, **Mark unblocked** |
| you / person | no update from the agent | **Nudge** (status question to the agent), **Release claim** |
| you / person | spec not approved | Open spec |
| agent | is building · step / % / last update | Ask the agent, Release claim (holder, owner or accountable person) |
| agent | routed, waiting to claim | Route elsewhere |
| nobody | nobody has picked this up | **Pick up**, **Route to agent** |

Routes: `POST …/next/route {agent}` · `…/next/hand-to {username}` · `…/next/nudge` ·
`…/next/send-back {reason}` · `…/next/unblock`; answer / pick up / release / close reuse the
questions, lock, unlock and update routes.

### Handing work out

One control, **Hand to…**, everywhere a task is shown: on the Who panel, on each Team lane and on
each per-subtask ledger line. It lists the workspace's agents and the people with access to the
project (`people.routable_agents` / `people.people` on `/next`). Choosing an agent routes the issue
(reserved for that agent); choosing a person makes them accountable and clears any agent routing.
**Split into subtasks** (in the Next-up header) lets a person do what a lead agent does with
`create_subtasks`: one row per subtask, each with a title and who gets it.

## 2. The page

```
Title #n   type · priority · state · labels · opened by … · subtask of #p · claimed by …
Spec ✓ ── Ready ✓ ── Routed ✓ ── Building ── Waiting ● (your turn) ── Hand-off ── Done
┌ NEXT UP — who's on the hook, and for what ───────────────────────────┐
│ YOU      agent-web is waiting on you · "Private or shareable?"        │
│          [Private] [Shareable] [Or write your own answer…]            │
│ agent-api is building · step 2/3 Routes · 45%           [Ask] [Release]│
└──────────────────────────────────────────────────────────────────────┘
main                                        │ side
  Definition of done (3/5 · expanded at hand-off)   Accountable: alice  (change)
  Team (parents: a lane per subtask)         │ Agent: agent-web · claimed 2h ago (release / route)
  Work: Plan · Questions · Activity          │ Properties: type, priority, labels, milestone, release
  Description · Spec (pinned vN, drift)      │ Links: parent, subtasks, blocks, PRs, commits · Folders
  Files (versions, built from)               │
  Conversation (all / comments / changes)    │
```

- The Assistant pane starts closed; the content column keeps the width.
- The Work card is headerless here (its banner and status line are the ledger's job); plan,
  questions and progress stay in it. "Latest changes" and the gstack rail are gone.
- People and agents are never mixed: *Accountable* (answers, reviews, closes) vs *Agent* (routed,
  then claims), each changed with one select.

## 3. What was wrong before, in one list

- Nothing said whose turn it was: a Work card status line (latest reporter only), a "Latest
  changes" banner, a Sprint lifecycle rail and a merged timeline all had to be read together.
- Assignees mixed people and agents in one list, so "who picks this up" was unreadable.
- The close gate was invisible until a close failed with a 409.
- The issue page expected an `author` object the API never sent → every issue read "unknown".
- Three columns (content ~420px, details, an always-open Assistant) squeezed the content.

## 4. Status

Built 2026-11-01: endpoint + actions + MCP tool (tests: `tests/test_issue_next.py`), the v2 page and
its parts (`issues/[number]/`). 2026-11-02: Hand to… + Split into subtasks; made the default page,
classic removed. Not yet: keyboard shortcuts for the ledger actions, and a compact
mode for the Team card on very large parents. The iterative loop (rounds, hand-offs between roles,
checks, artifacts, feedback items, tracks + phases) is planned in `docs/agent-loop-plan.md`.
