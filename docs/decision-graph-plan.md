# Decision Graph — first-class Decisions, Evidence & Assumptions as shared org objects

## Thesis

The product is a **shared cloud workspace whose durable objects are the product-reasoning graph** —
projects, requirements, **decisions, assumptions, evidence**, stakeholders, metrics, implementation
status — not a chat transcript. Chat (`/ask`, the Builder) is *one way to manipulate that model*; the
model is the product. Because PM work is collaborative, every object is **URL-addressable and
shareable**: `workspace/acme/refunds/decisions/143` is an organizational object a non-user
(Sales, Eng, Design, leadership) can open, see evidence + alternatives, comment/approve, and leave —
no install, no agent session, no terminal. A **Product Agent** watches the graph and keeps it honest:
it surfaces unresolved decisions, risky unvalidated assumptions, requirements lacking evidence, and
scope changes needing re-approval, offering `Investigate / Ask owner / Decide`.

The moat is the **reasoning + traceability layer over the decision graph**
(Requirement ← satisfied-by ← Decision ← justified-by ← Evidence; Assumption ← validated-by ←
Evidence), plus an agent that maintains its integrity — *not* the doc editor. We do **not** rebuild
Notion.

### The agent's job: gather answers, then author

The competitor framing — voice/idea → structured spec — optimizes **transcription**: it assumes the
decision already lives, correct, in the PM's head and just needs capturing. But the signals that make
a decision *right* are precisely the ones **not** in the PM's head — they're in the **data**, in
**colleagues'** knowledge, and in what **customers** are actually hitting. Faster capture of an
under-informed decision just ships wrong specs faster. So the Product Agent's loop is
**collect answers → author → ratify**, not "author":

```
1. Detect a gap     — open decision · requirement lacking evidence · risky unvalidated assumption
2. Collect answers  — query the data · ask the owner/stakeholder · mine the support signal
3. AUTHOR           — draft the decision / spec / requirement, GROUNDED in what came back
4. Human ratifies   — the existing release gate
```

Authoring is still the deliverable; the difference is **ordering and grounding** — we author *from
the answers*, and the artifact carries the **evidence chain** it was built from (spec → query result
→ colleague's answer → support ticket). That traceable chain is the moat, not the prose.

### Agents run anywhere; the model and the gate stay ours

The collect→author loop does **not** have to run inside our UI — or even our infrastructure. The
collectors are naturally external (people answer in **Slack**, data lives behind our **MCP /
kb NL→SQL**, support signal lives in the support system), and the authoring can be driven by the PM's
own coding agent (Claude Code / Cursor), a hosted background worker, or the ROS orchestrator. What
stays server-side is the **system of record** — the decision graph, the governed **write path**, and
the **human-ratify gate**. An external agent may *execute* (draft a decision, attach evidence, propose
a spec) but never *release*: everything it writes lands as a **proposal pending ratification**, never
a direct commit. **MCP + the authed API is the contract**, and the write path is the **security
boundary** (scoped per-agent identity, tenant-scoped tools). This is the execute-vs-release split
applied to *where the agent physically runs* — and it lets us meet the PM where they already are
(their IDE, Slack, their agent) instead of app-binding them the way a Chrome-extension authoring tool must.

## What already exists (the substrate)

- **`Decision`** object (`models/decision.py`, migration 0099): forward-only capture of a
  human choice over agent-surfaced options — sourced from `askuserquestion` / `spec_mcq` /
  `proposal` / `steer`. Fields: `prompt`, `options` (JSONB), `chosen`, `rationale`,
  `status` (pending/decided/superseded), `decided_by/at`, repo/workspace scoping.
- **`GET /decisions`** — read-only Governance digest, tenant-scoped; Builder **Decisions** tab.
- **Specs / SpecSections / AcceptanceCriteria / Issues / Comments / DocumentReviews / Mentions** —
  the requirement + collaboration substrate. **FGA/RBAC**, workspace scoping, sharing.
- **`kb.*` runtime NL→SQL** + **MCP `query_project_data`** — the "Search / Ask AI" surface over the
  whole typed graph. **Self-healing embeddings + HNSW + rerank** for semantic `/ask`.

So we are **not** greenfield. The gaps are the *collaboration* and *reasoning* layers on top of the
capture substrate.

## Gaps vs. the thesis

| Thesis capability | Today | Gap |
|---|---|---|
| Decision has an accountable **owner** | `decided_by` (who chose) only | add `owner_id` |
| **Multi-stakeholder approval** ("@Raj approve") | single `decided_by` | `decision_approvals` (approve / request-changes per user) |
| **Human-authored** decision-to-make | only agent-captured sources | add `source = "manual"` + create API |
| **URL-addressable decision page** + external approve | Builder digest only | `/{owner}/{repo}/decisions/{id}` page + magic-link approve |
| **Evidence** as first-class, linkable | — | `Evidence` object (AI-extracted + human-ratified) |
| **Assumptions** with risk + validation | — | `Assumption` object |
| **Requirement ↔ Decision** edges | generic `source_ref` | explicit links |
| **Proactive Product Agent** | reactive `/ask` + advisor bits | a pass that **gathers answers** (data/people/support) → **authors** proposals + an inbox |
| **Active evidence collection** | mention→Slack *notifies*; kb query is human-invoked | reply-as-evidence loop + agent-invoked data queries + support mining |
| **Agents run outside the app** | MCP `query_project_data` (read-only) | governed **write path** so external agents author *proposals* (execute-not-release) |

## Design principles

1. **AI drafts, human ratifies** (reuse the AC-extraction pattern) — decisions/evidence/assumptions
   are auto-extracted from specs, clarifying questions, and chat so the graph is never hand-populated
   from scratch (the empty-graph trap). Humans confirm/edit.
2. **Ontology discipline** — a **Requirement** is a spec section / AC (existing); a **Decision** is a
   choice that shapes requirements; **Evidence** justifies decisions/requirements and validates
   assumptions. Edges are explicit and typed. No new object duplicates an existing one.
3. **Forward-only capture stays** — human-authored decisions are just another `source` on the same
   table; the digest, reuse-mining, and per-run panel keep working.
4. **Everything queryable** — every new object gets a `kb.*` view so the Product Agent and
   `query_project_data` can reason over it.
5. **Gather-then-author.** The Product Agent's unit of work is *closing an evidence gap*: it collects
   answers (data query · ask a person · support signal) and only *then* drafts the decision / spec /
   requirement that resolves the gap, with the evidence attached. No authoring from an empty graph or
   an unvalidated idea. (This is principle 1 — "AI drafts, human ratifies" — with the drafting made
   *downstream of active answer-collection*.)
6. **Agents are external; the record is not.** The model, the write path, and the ratify gate are
   server-side and governed. Agents/collectors run anywhere (Slack, Cursor / Claude Code, a hosted
   worker, the ROS orchestrator) and reach us via **MCP + API**, writing **proposals only** — execute,
   never release. Scoped per-agent identity + tenant-scoped tools make the write path the security
   boundary.

## Staged delivery

**Increment 1 — Collaboration backend (THIS PR).**
- `Decision.owner_id` (accountable owner) + `source = "manual"` (human-authored).
- `decision_approvals` table: one `(decision, user)` verdict — `approved | changes_requested |
  pending` + comment. Unique per user per decision.
- Write API on the existing `/decisions` router: `POST /decisions` (create manual),
  `GET /decisions/{id}` (detail + approvals), `POST /decisions/{id}/decide` (choose + rationale →
  decided), `POST /decisions/{id}/assign-owner`, `POST /decisions/{id}/approvals` (my verdict),
  `POST /decisions/{id}/reopen`. Tenant-access enforced via the proposals access helpers.
- `kb.decisions` + `kb.decision_approvals` views (tenant-scoped) so the agent can count open
  decisions, decisions without an owner, pending approvals, etc.
- Tests.

**Increment 2 — Decision page + Builder surfacing (frontend).**
- `/{owner}/{repo}/decisions/{id}` — goal/question, alternatives, evidence, owner, approval state,
  `Decide` / `Approve` / `Request changes`. Read-first, shareable URL.
- Builder right-rail **Product Agent** panel: open decisions (count + list), `Ask owner` / `Decide`.

**Increment 3 — External approver flow.**
- Scoped magic-link so a non-user opens one decision, sees evidence + alternatives, comments/approves,
  leaves — fully audited. Per-object grant; no full onboarding.

**Increment 4 — Evidence object + collectors.**
- `Evidence` (source, type, url, strength, snippet, `collected_by`, `collected_via`) attachable to
  decisions/requirements/assumptions; `kb.evidence` view.
- **Collectors** — the *active* gathering step; one interface, three implementations:
  - **Data** — runs kb NL→SQL / `query_project_data` and records the result as evidence.
  - **People** — upgrades the existing mention→Slack DM from a *notification* into a **capture loop**:
    ask the owner/stakeholder, and the **reply comes back attached as Evidence** (attributed), not
    just an inbox comment.
  - **Support** — mines the support KnowledgeHub / tickets for matching signal.
- Evidence is AI-collected/extracted **then human-ratified** (reuse the AC-extraction pattern).

**Increment 5 — Assumptions object.**
- `Assumption` (statement, risk level, validation status) ← validated-by ← Evidence; `kb.assumptions`.

**Increment 6 — Proactive Product Agent (collect → author → ratify).**
- A pass (reuse spec-advisor / clarifying-question / gate-checker machinery) that finds gaps — open
  decisions, risky unvalidated assumptions, requirements without evidence, ACs without tests, scope
  changes needing re-approval — then, per gap, **dispatches collectors** (data / people / support) to
  gather the missing answers and **authors** the resolving artifact (draft decision / evidence / spec
  edit) as a **proposal pending ratification** → inbox + right-rail nudges.
- Runs as a hosted worker today; because it writes only via MCP/API **proposals**, the *same* loop can
  be driven by an external agent (the PM's Claude Code / Cursor) or the ROS orchestrator without
  changing the boundary. See design principles 5–6.
- **Detailed design:** the event→ask→suspend→resume→author contract, the pending-ask correlation
  model, Slack DM ingestion, and the out-of-process agent registration/delivery (push vs pull) are
  specced in **`async-agent-loop-plan.md`** (grounded in the existing `AgentDefinition`/`AgentRole`
  control-plane + `AgentRun` + `event_bus`).

## Open questions

- **Requirement object:** promote a dedicated `Requirement` entity, or keep SpecSection/AC as the
  requirement and add typed edges to Decisions? (Lean: keep SpecSection/AC; add edges — avoid object
  proliferation.)
- **Approver policy:** free-for-all approvals vs. a required approver set / quorum per decision.
- **External identity:** magic-link anonymous-ish approver vs. lightweight guest accounts (audit +
  revocation implications).
- **Proposal write-path:** how do external-agent writes stage for ratification — reuse the existing
  `proposal` source/table, or a dedicated `pending`/`draft` status on each object with an actor +
  provenance stamp? (Whichever, it must be the single choke point where execute→release is enforced,
  regardless of which agent/host wrote it.)
