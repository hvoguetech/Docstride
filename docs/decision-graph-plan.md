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
| **Proactive Product Agent** | reactive `/ask` + advisor bits | a pass that flags gaps + an inbox |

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

**Increment 4 — Evidence object.**
- `Evidence` (source, type, url, strength, snippet) attachable to decisions/requirements/assumptions;
  AI-extracted from tickets/specs/chat + human-ratified; `kb.evidence` view.

**Increment 5 — Assumptions object.**
- `Assumption` (statement, risk level, validation status) ← validated-by ← Evidence; `kb.assumptions`.

**Increment 6 — Proactive Product Agent.**
- A background pass (reuse spec-advisor / clarifying-question / gate-checker machinery) that maintains
  graph integrity: open decisions, risky unvalidated assumptions, requirements without evidence, ACs
  without tests, scope changes needing re-approval → an inbox + the right-rail nudges.

## Open questions

- **Requirement object:** promote a dedicated `Requirement` entity, or keep SpecSection/AC as the
  requirement and add typed edges to Decisions? (Lean: keep SpecSection/AC; add edges — avoid object
  proliferation.)
- **Approver policy:** free-for-all approvals vs. a required approver set / quorum per decision.
- **External identity:** magic-link anonymous-ish approver vs. lightweight guest accounts (audit +
  revocation implications).
