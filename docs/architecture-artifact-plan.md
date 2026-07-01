# Architecture Artifact — Plan

**Status:** Proposed
**Owner:** Marut
**Tracker:** TBD (feature under the Release Planning / Agent pipeline epic)
**Date:** 2026-07-01

---

## 1. Problem

Our spec captures *what* to build (goal, scope, functional requirements, acceptance
criteria) and our code captures *how* it's implemented. Neither captures the **system
shape**: the components/services and their responsibilities, sync-vs-async boundaries,
which **queues** carry what, **caching** strategy, data stores and schema ownership,
retries/idempotency, observability, and the non-functional targets (latency, QPS,
scale, failure modes).

Today those decisions live nowhere durable — they're implied in code, scattered in
Slack, or re-derived per issue. Consequences:

- Implementer agents reinvent the topology per issue instead of building *within* a
  decided shape.
- There is **no accountable record** of high-consequence, hard-to-reverse decisions
  (e.g. "scoring is async via a queue") — no ADR, no approval, no rationale.
- The Reviewer has nothing to check *conformance* against beyond the spec.
- A release can start implementation before its cross-cutting design is settled.

**Goal:** make **architecture a first-class, human-approved artifact** that sits above
individual specs, is partly *structured data* (not just prose), gates release
readiness, and flows down as machine-readable constraints into the Planner, Implementer,
and Reviewer.

### Why architecture is not "a section of the spec"

Architecture decisions are **cross-cutting** — one caching choice or one queue constrains
many issues across many specs. A spec is per-feature; architecture is per-release/epic.
Folding it into a spec section couples decisions to a single feature and loses the
cross-feature constraint. It's a distinct altitude:

| Layer | Question | Artifact | Altitude | Accountability |
|---|---|---|---|---|
| **Spec** | *What* & *why* | requirements + ACs | per-feature | human approves readiness |
| **Architecture** | *What shape* — components, queues, caching, stores, topology, NFRs | design doc + ADRs | **per-release / per-epic** | **human approves ADRs** |
| **Code** | *How*, within the shape | diff + tests | per-issue | agent executes; human ships |

---

## 2. Key insight: prose vs. structured is the real decision

The artifact can be represented two ways, and the choice is what "schema" actually means:

- **Pure prose** (markdown in a `Document`, like specs today): easy, but the product can't
  *do* anything with it — no diagram, no completeness checks, no constraint injection.
  It's a wall of text you trust.
- **Structured** (typed records for the parts agents reason over — components, connections,
  queues, caches, data stores, NFRs, ADRs, open questions — with prose only for rationale):
  unlocks rendering, validation, and downstream constraint flow.

**Recommendation: hybrid.** Structure the entities agents/product must reason over; keep
prose for rationale inside ADRs. This is the shape below.

---

## 3. The schema (hybrid, stored in `Document.content_json`)

A worked example — async spec-scoring in our own product — to make it concrete:

```json
{
  "components": [
    { "id": "api",    "name": "FastAPI API",   "responsibility": "handles doc saves", "stack": "Python/FastAPI" },
    { "id": "worker", "name": "Scoring worker", "responsibility": "consumes scoring jobs" }
  ],
  "connections": [
    { "from": "api",    "to": "scoring_queue", "transport": "async_queue", "contract": "ScoringJob{doc_id, revision_id}" },
    { "from": "worker", "to": "anthropic",     "transport": "sync_http" }
  ],
  "queues": [
    { "name": "scoring_queue", "producer": "api", "consumer": "worker", "delivery": "at_least_once", "dlq": true }
  ],
  "caches": [
    { "name": "quality_score", "store": "redis", "key": "doc:{id}:score", "invalidate_on": "revision_created" }
  ],
  "datastores": [
    { "name": "postgres", "owner": "api", "holds": ["documents", "spec_quality_scores"] }
  ],
  "nfrs": [
    { "metric": "scoring_latency_p95", "target": "< 30s (async)", "rationale": "advisory, must not block save" }
  ],
  "adrs": [
    { "id": "ADR-1", "decision": "scoring runs async via queue", "alternatives": ["inline in request"],
      "why": "slow LLM call must not block the save path", "status": "proposed" }
  ],
  "open_questions": [
    { "q": "reuse the existing worker service or add a new one?", "options": ["reuse", "new"], "status": "open" }
  ]
}
```

### Field reference

| Entity | Required fields | Notes |
|---|---|---|
| `components[]` | `id`, `name`, `responsibility` | `stack` optional; `id` is referenced by connections |
| `connections[]` | `from`, `to`, `transport` | `transport ∈ {sync_http, async_queue, event, direct_call}`; `contract` optional |
| `queues[]` | `name`, `producer`, `consumer` | `delivery ∈ {at_most_once, at_least_once, exactly_once}`; `dlq` bool |
| `caches[]` | `name`, `store`, `invalidate_on` | `key` pattern; TTL optional |
| `datastores[]` | `name`, `owner`, `holds[]` | `owner` is a component `id`; enforces single-writer clarity |
| `nfrs[]` | `metric`, `target` | `rationale` recommended |
| `adrs[]` | `id`, `decision`, `why`, `status` | `status ∈ {proposed, accepted, superseded}`; `alternatives[]` |
| `open_questions[]` | `q`, `status` | `status ∈ {open, resolved}`; `options[]`, `resolution` |

Prose (context, narrative rationale, diagrams-as-text) lives alongside in the document
body / revision `content_text`, exactly like specs.

> **Palette-bound fields.** The provider-ish values — `queues[].name`, `caches[].store`,
> `datastores[].name`, and any component `stack`/host — are **picks from the workspace's
> Tech Stack Profile (§6.2)**, not free text. The Architect chooses from what you already
> run; a gap becomes an `open_question`.

---

## 4. What the schema buys us

Because it's data, not prose, the product can:

1. **Render** a component/topology diagram from `components` + `connections`.
2. **Validate** (the Structure-agent pattern applied to architecture):
   - every `connections.from/to` and `datastores.owner` references an existing component `id`;
   - every queue has both a `producer` and a `consumer`;
   - every component a release's specs touch appears here;
   - **gate:** release cannot go `agent_ready` while any `open_questions.status == open` or any `adrs.status == proposed`.
3. **Inject constraints downstream**: an Implementer on an issue touching `worker`
   automatically receives the relevant `connections`, `queues`, and `caches` in context —
   it builds within the decided shape. The Reviewer checks conformance against the same records.

---

## 5. Mapping to existing primitives (not a new subsystem)

It parallels specs exactly:

- **Storage:** a `Document` with `category = "architecture"`, the schema in `content_json`,
  flowing through the **existing readiness gate** (`draft → in_review → agent_ready`).
- **Validation:** an `architecture_structure` service = sibling of `spec_structure.py`.
  Its "rubric" is *this JSON schema + the §4.2 rules* instead of the 13-element prose rubric.
  Checks recorded in a table paralleling `SpecStructureCheck`.
- **Accountability:** same human-approval gate, applied to `adrs` and `open_questions`
  (agents *propose/devise*; a human *accepts*). Consistent with
  `accountability-sits-with-humans`.
- **Release link:** a release references its architecture doc; **release readiness depends
  on that doc being `agent_ready`** when the release is flagged topology-changing.

---

## 6. The Architecture Planner (Architect agent)

Distinct from Planner/Implementer/Reviewer — different altitude, different accountability.

### 6.1 Role & I/O

- **Reads:** the release's specs + goal, the *current* system (existing components/infra),
  constraints (scale targets, budget, latency), **and the Tech Stack Profile (§6.2)**.
- **Produces:** the schema above — components, connections, queues, caches, stores, NFRs, ADRs.
- **Asks:** surfaces `open_questions` for the human (sync vs async? expected QPS? consistency?
  new queue or reuse?). This is the "devise and ask for approval" loop.
- **Never:** accepts its own ADRs or resolves its own open questions — a human does.

Downstream: **Architect → Planner → Implementer → Reviewer**, with human gates at
**architecture approval** and **ship**.

### 6.2 The Tech Stack Profile (the palette)

Architecture choices should not be greenfield each time. The workspace already runs on
certain providers (AWS, GCP, Railway, …) and, within those, specific services. The
**Tech Stack Profile** is a reusable inventory the Architect *picks from* — mapping every
needed capability (queue, cache, relational DB, object storage, compute, …) onto something
you already have, and only *asking* when there's a gap.

```json
{
  "providers": {
    "aws":     { "services": ["S3", "SQS", "RDS", "CloudFront"] },
    "gcp":     { "services": ["Pub/Sub", "Cloud SQL"] },
    "railway": { "services": ["Postgres", "Redis", "Buckets", "Service hosting"] }
  },
  "capabilities": {
    "queue":          ["aws:SQS", "gcp:Pub/Sub"],
    "cache":          ["railway:Redis"],
    "relational_db":  ["railway:Postgres", "aws:RDS"],
    "object_storage": ["aws:S3", "railway:Buckets"],
    "compute":        ["railway:Service hosting"]
  }
}
```

**Scope — two levels (workspace default + repo override):**

- A **workspace-level** profile is the shared palette across all repos (infra is owned at
  this altitude). This is the default.
- A **repo** may **narrow** (a repo only uses a subset) or **add to** it (a repo-specific
  service). Resolution is workspace ∪ repo-additions, minus repo-exclusions. The Architect
  reads the *resolved* palette for the repo it's planning.

**How the Architect uses it:**

1. Needs a **queue** → sees `capabilities.queue = [SQS, Pub/Sub]` → picks one; if two are
   equally valid, raises an `open_question`: *"Needs a queue — you have SQS and Pub/Sub;
   which for this component?"*
2. Needs a capability **not** in the palette (e.g. full-text search) → `open_question`:
   *"Needs search; you're on AWS/GCP — add OpenSearch, or use Postgres FTS?"* — the answer
   can **write back** into the profile, so next time it's just there.

This makes the "devise and ask" loop concrete: the *asks* are palette gaps or ties; the
*approvals* are provider/service picks (human-resolved, per accountability).

### 6.3 Setup wizard — three population paths (all available)

The profile is built via a wizard that offers all three, mixable:

1. **Manual pick** — declare providers + services explicitly in a settings UI. Simple, accurate.
2. **Auto-detect from infra** — infer from connected accounts / config: the **Railway API**
   (Postgres/Redis/Buckets you already run), connected **AWS/GCP** accounts, repo deploy
   config. Less typing; requires the integration.
3. **Agent-proposes, you confirm** — the Architect infers likely services from the codebase
   and deploy setup and asks you to confirm them into the profile.

The wizard seeds the profile once (auto-detect + agent proposal), then the human confirms/
edits (manual), and it stays editable. Write-backs from §6.2 open-question resolutions keep
it current over time.

### Boundary rule (conditional, release-altitude)

If a feature doesn't change the system shape (no new component, queue, store, or scale
concern), it **skips** the Architect and references the existing architecture. Don't drag
an ADR behind every trivial bug fix.

---

## 7. Phased plan

- **Phase 0 — schema + validation (no UI):** define the JSON schema (§3) and the
  `architecture_structure` validator (§4.2). Advisory only, fail-open.
- **Phase 1 — document type + gate:** `architecture` category/type on `Document`, through
  the readiness lifecycle; open-questions + ADR-status enforced before `agent_ready`.
- **Phase 2 — Tech Stack Profile + wizard (§6.2–6.3):** workspace-default + repo-override
  storage; wizard with manual / auto-detect / agent-proposes paths. Palette-bound fields
  (§3) validate against the resolved profile.
- **Phase 3 — Architect agent:** generate/refine the schema from a release's specs *and the
  resolved palette*; raise open questions (incl. palette gaps/ties); propose ADRs (human accepts).
- **Phase 4 — the sellable surface + inject:** render the **agent's stack-aware
  architecture** as a topology diagram (see §9); auto-inject relevant slices into
  Planner/Implementer/Reviewer context; release-readiness-on-architecture gate.

---

## 8. Open questions (for this plan)

1. **Granularity of structure** — is the §3 field set right, or do we start narrower
   (components + connections + ADRs only) and grow?
2. **Diagram source** — render from `components/connections`, or also accept an embedded
   Mermaid block in prose?
3. **Reuse vs. new store for `holds`** — do we validate `datastores.owner` as single-writer
   (one owner per store) or allow shared ownership?
4. **Release flag** — how is "topology-changing" set on a release (human toggle vs. inferred
   from whether any linked spec adds a component/queue/store)?
5. **ADR identity** — repo-scoped `ADR-N` numbering, or global?
6. **Profile taxonomy** — do we ship a fixed capability vocabulary (queue, cache,
   relational_db, object_storage, compute, search, …) so the Architect can reason
   generically, or keep it open-ended per workspace?
7. **Auto-detect surface** — which integrations for Phase 2 auto-detect first? (Railway API
   is closest to home; AWS/GCP need connected accounts.)
8. **Write-back approval** — when an open-question resolution adds a service to the palette,
   is that an implicit profile edit, or does it need a separate human confirm?

---

## 9. The diagram: sells vs. delivers

The auto-rendered topology diagram is the most **demo-able** output — it's how this feature
wins a pitch, a design partner, a screenshot. That's real value, and we build it. But two
jobs are easy to collapse, and they have different requirements:

- **Sells** (acquisition): the wow moment. Curated, visual, high-impact.
- **Delivers** (retention): the palette constraining agents, the ADRs, the injection into
  code — the reasons people keep using it after the demo.

The trap is *confusing them*: shipping the diagram and believing the feature now works, or
letting the diagram's needs distort the schema.

**The rule that resolves it:** a diagram of boxes a human typed is a commodity — Lucid,
Miro, C4, Notion all have it, and it doesn't sell. What sells is **what's behind the
diagram**:

> "The agent read my specs, designed this architecture *constrained to my actual AWS +
> Railway services*, asked me the two questions that mattered, recorded the decisions —
> and now the coding agent builds *inside* that shape."

So the diagram's **content must be the agent's stack-aware output**, not a manual drawing
canvas. That's why it's Phase 4, *after* the Profile (§6.2) and Architect (§6.3/Phase 3)
exist — rendering the real thing, narrow but genuine, beats a beautiful drawing tool with
nothing behind it. Build the diagram; just don't build *Lucidchart* and call it the feature.
