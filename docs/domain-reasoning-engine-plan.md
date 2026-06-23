# Domain-Aware Requirement Reasoning Engine — Design & Plan

Status: **design** (no code yet). Companion to `spec-gate-and-lock-plan.md` and the
Context Supply Chain epic (`cxo`).

## 1. Goal

A reasoning engine that brings **domain expertise** (e-commerce, fintech, edtech,
insurance, healthcare, …) to bear on a spec and **continuously challenges it** —
surfacing missing requirements, edge cases, and compliance gaps — until the spec is
genuinely complete, not merely syntactically filled in (every section has an AC).

Today a spec can reach `agent_ready` once a human approves it and every section carries
≥1 acceptance criterion (`gate_checker._check_has_acceptance_criteria`). That checks
*presence*, never *adequacy*. This engine adds the adequacy bar.

## 2. Alignment with the platform's core principle

`accountability-sits-with-humans`: agents **advise and execute**; humans **approve and
assign responsibility**. Therefore:

- The engine **challenges, classifies, and proposes** ACs/edge-cases (agent-type work).
- A **human** decides a critical finding is resolved or **waives** it (human-only, like
  `update-ac-status 'waived'` and spec approval today).
- The engine never silently mutates a spec or auto-approves it.

## 3. Locked design decisions

| Fork | Decision |
|---|---|
| Domain knowledge representation | **Hybrid** — curated per-domain rubric packs *ground* the LLM's reasoning (auditable + flexible). |
| Loop model | **Autonomous convergence** — engine runs rounds challenge→propose→re-challenge until no new high-severity gaps (or max rounds), then a **human signs off**. |
| Relationship to readiness gate | **Hard gate** — a spec cannot go `agent_ready` while unresolved **critical** findings exist. |

## 4. Architecture

### 4.1 Domain Knowledge Packs (the "curated" half of hybrid)

A pack is a structured rubric the engine checks a spec against. Authored as
**versioned YAML in-repo** (`apps/api/app/domain_packs/*.yaml`), seeded into Postgres,
and **also surfaced as `durable_knowledge` context units** so they are versioned,
provenance-tracked, retrievable, and human-verifiable through the existing supply chain.

```
DomainPack
  slug            ecommerce | fintech | healthcare | insurance | edtech | ...
  name, summary
  version         bump triggers re-challenge of specs scored against the old version
  dimensions[]    DomainDimension

DomainDimension          # a theme the spec must address
  key                    # e.g. payments.idempotency
  title, why_it_matters
  category               # functional | security | performance | ux | compliance
  default_severity       # critical | high | medium | low
  compliance_refs[]      # e.g. PCI-DSS 3.2, HIPAA §164.312, GDPR Art.17
  probes[]               # concrete interrogation prompts the LLM must answer
```

Seed packs (illustrative dimensions):
- **ecommerce**: cart/inventory consistency, payment idempotency & retries, refunds/
  chargebacks, partial fulfilment, tax/currency, fraud, oversell, price-change races.
- **fintech**: double-entry ledger integrity, idempotency keys, reconciliation,
  KYC/AML, PCI scope, transaction immutability/audit, rounding, dispute flows.
- **healthcare**: PHI handling, HIPAA audit trails, consent, access minimisation,
  breach notification, data retention/right-to-delete interplay.
- **insurance**: underwriting rules, claims lifecycle, regulatory state-by-state
  variation, premium calc, fraud, policy versioning.
- **edtech**: FERPA/COPPA, accessibility (WCAG), minor consent, grade integrity.

> Packs may be **seeded** from external domain schemas / ontologies (TM Forum SID, schema.org, FHIR, …) used strictly as completeness-challengers — never as the spec's vocabulary or the IR's data model — with `source` / `source_version` / `license` provenance recorded per seeded dimension; see §4.9.

### 4.2 Domain classification

An LLM step (agent-type) maps a spec → one or more packs with confidence; a **human can
override** (assigning the domain is responsibility-bearing). Stored on the document
(e.g. `Document.domain_tags` JSON, or a `document_domain` join table to `DomainPack`).

### 4.3 The challenge / convergence loop

Autonomous, second-order-aware. Each round:

1. **Assemble context** for the LLM: the spec's sections + current ACs (as chunks via the
   existing `chunking`/`context_assembly` pattern, token-budgeted), the selected pack's
   dimensions+probes, the **findings proposed so far this run**, and prior-round answers.
2. **Challenge** (one structured LLM call, JSON via tool-use): for every probe, classify
   coverage `covered | partial | gap`; for each gap/partial emit a finding
   `{dimension_key, probe, severity, category, rationale, proposed_ac, evidence_needed}`.
3. **Dedup** new findings against this run's accumulated set (by `dimension_key`+probe,
   with a semantic-similarity backstop) so the loop doesn't churn the same gap.
4. **Second-order step**: treat the round's *proposed* ACs as if present and re-challenge —
   surfacing dependent gaps (add refunds ⇒ refund-fraud ⇒ partial-refund tax recalc).
5. **Termination**: converged when **K consecutive rounds add no new finding at severity
   ≥ high** (K=1 default), OR `max_rounds` (default 5) hit. Always emit a final report.

"Complete" ≝ *the loop has converged AND no `open` finding has severity `critical`.*
(High/medium/low may remain as accepted risks — humans decide.)

### 4.4 Findings & run records

```
SpecChallengeRun           # one interrogation, auditable
  document_id, revision_id # snapshot the spec version challenged (staleness anchor)
  domain_pack_slugs[], pack_versions
  model, rounds, converged, token_usage, summary
  status: running | converged | max_rounds | error
  created_by_type = agent

SpecFinding
  run_id, document_id, section_id (nullable), domain_pack_slug, dimension_key
  severity      critical | high | medium | low
  category      functional | security | performance | ux | compliance
  title, rationale, proposed_ac, evidence_needed
  status        open | accepted | resolved | waived
                # accept→spawns an AcceptanceCriterion (execute: agent ok)
                # waive→human-only (accountability), records waiver rationale
  resolved_by (FK User), round
```

Findings also persist as a `decision` context unit + the run as agent-trace events
(reuse `agent_trace` infra) so the interrogation is replayable and provenance-ranked.

### 4.5 LLM client service (net-new infra)

`apps/api/app/services/llm.py` — first LLM call in the backend. Anthropic SDK; default to
the latest Claude (Sonnet 4.6 for the loop's volume, Opus 4.8 for hard classification/
final synthesis — confirm exact model IDs against the `claude-api` skill at build time).
Structured output via tool-use/JSON schema. Token budgeting reuses `token_counter` +
`tiktoken` (already a dep). **Async**: a run can take many seconds × rounds — execute as a
background task with a polled status (`SpecChallengeRun.status`); never block the request.
Config: `ANTHROPIC_API_KEY`, model overrides, `max_rounds`, per-run token ceiling. Graceful
degradation when no key configured (engine becomes advisory no-op, gate falls back to today's behaviour).

### 4.6 Hard gate integration

Two enforcement points, matching how the codebase already splits them:

1. **Spec approval (`draft/in_review → agent_ready`)** — enforced at the API layer in
   `documents.py` (per `SPEC_READINESS_TRANSITIONS`). Inject: *reject approval while any
   linked finding is `open` + `critical`*. The approver must resolve or waive each first.
2. **Issue claim/close gate** — add a data-driven condition
   `no_unresolved_critical_findings` to `gate_checker._check_condition` (clean `elif` +
   one `_check_*` method), so repos can also bind it to `agent_ready`/close transitions via
   a `TransitionGate` row. Optionally promote to `BASELINE_CONDITIONS` once proven.

Staleness: a finding is anchored to `revision_id`; if the spec materially changes, mark the
run stale and require re-challenge (mirrors `spec_transactions` staleness for ACs).

### 4.7 API surface (under `/repos/{owner}/{repo}`)

```
POST  /docs/{docId}/challenge            kick off a run (async) -> {run_id}
GET   /docs/{docId}/challenge/{runId}    run status + findings
GET   /docs/{docId}/findings             list findings (filter by severity/status)
POST  /findings/{id}/accept              create an AcceptanceCriterion from proposed_ac
POST  /findings/{id}/waive               human-only; records rationale
GET   /domain-packs                      list packs; POST classify / override (human)
```

### 4.8 UI touchpoints (`apps/web`)

- "Challenge spec" action on the document editor / review screen; run progress indicator.
- Findings panel grouped by dimension & severity with accept / waive actions.
- Gate banner on the approve control: "N critical gaps must be resolved before agent-ready."
- Domain-tag chips with human override.

### 4.9 External domain schemas as rubric-pack seeds

Commonly-available external schemas and ontologies (schema.org, TM Forum SID, HL7 FHIR, FIBO, ACORD, …) are useful to this engine in **exactly one role**: as a **seed and completeness-challenger** for the §4.1 rubric packs — and explicitly **not** as the canonical data model. They are *domain knowledge the engine interrogates a spec against*; they never become the spec's vocabulary or the IR's truth.

Adopting an external schema *as the canonical model* would manufacture the very synonym/terminology drift the consistency gate exists to catch (see `spec-quality-gate-plan.md`, rule 6 "Intra-doc consistency" and the same-entity/param-id collision class, e.g. REC-L14): forcing this product's `booking` / `service_instance` to be re-spelled as schema.org `Order` creates a permanent mapping seam, two competing vocabularies for one concept, and migration debt — drift by construction. The right move is the inverse: keep our vocabulary; let the external standard *ask whether our vocabulary is complete*. A seeded dimension does not say "rename `booking` to `Order`"; it says **"a complete order-like lifecycle usually also handles cancellation and refund-on-failure — does yours?"**

This stays inside the posture this document already locks. External standards seed §4.1 packs, are surfaced as the same `durable_knowledge` context units (§4.1), and obey accountability-sits-with-humans: an externally-seeded dimension is **advisory until a human curates it**, and — per the §6 q2 pack-governance open question — a pack may be held to a `verified_by_human` bar before it is allowed to hard-gate (§4.6) at all, exactly as for any hand-authored pack. External seeding does not loosen that bar; if anything it argues for keeping it.

#### The role, precisely

| External schema used as… | Verdict | Why |
|---|---|---|
| **Canonical IR / spec data model** | **Net-negative — do not** | Manufactures synonym/terminology drift (the `spec-quality-gate-plan.md` consistency gate's whole job), plus mapping seams and migration debt. Wrong altitude for our lifecycle (e.g. it cannot model `service_instance` minting order: obligation events keyed on `customer_id` are consumed at K0 while `service_instance_id` is not minted until K5 — the partition-key/handoff concern behind REC-K1/REC-L17). |
| **Completeness / adequacy rubric** | **The real value** | A source of candidate `DomainDimension`s + `probes[]` for §4.1: "a complete X also handles Y — do you?" Auditable, additive, vocabulary-neutral. |
| **Leaf value-set / enum** | **Narrow** | Allowed-values constraints (currency, region, datetime, phone). These are payload/format concerns that belong with the **consistency gate's payload and completeness rules** in `spec-quality-gate-plan.md` (e.g. its rule 3 payload schema-diff, REC-L9), not with this reasoning engine. |

**schema.org is specifically the weakest source for an operational domain.** It is web-markup vocabulary at the wrong altitude and depth: it cannot express a stateful `service_instance` lifecycle with its grace/suspension/exit states, the producer→consumer event handoffs (the L11→K0 contract behind REC-L17), or partition-key/minting ordering. It overlaps with us **only on commodity leaf types** (currency, country, datetime, payment-status enum members). It earns a seat for `ecommerce` leaf-level seeding and as a generic order-lifecycle *checklist*, never as a model.

#### Source catalog by domain

Strongest external standard(s) per existing §4.1 pack slug. "License posture" governs the licensing subsection below; "example seeded dimensions" are illustrative `DomainDimension`s, not a redefinition of the §4.1 schema.

| Pack | Strongest source(s) | What it models | License posture | Example seeded dimensions |
|---|---|---|---|---|
| **telecom** (our own first domain) | **TM Forum SID + Open APIs / ODA** | CSP BSS/OSS reference model + REST APIs: Party/Customer, Product, Service (CFS vs RFS), Resource, Order (TMF622 Product Ordering, TMF641 Service Ordering), Account/Billing (TMF666), Inventory (TMF637/638) | **Membership / dual-license**: swagger/JSON code Apache-2.0 (reusable); human-readable spec PDFs RAND (cite / verbatim-copy with notice, **no modification** outside TM Forum projects/translation). Full ODA/Open API conformance certification requires paid membership | order-orchestration states (capture→validate→in-progress→completed/failed/partial, with order-item-level states), CFS-vs-RFS separation, installed-base / active-subscription, suspension/resume |
| **ecommerce** | **schema.org** Order / Offer / Service / OrderStatus / PaymentStatusType | Post-transaction commerce artifacts + status enums | **Open** — CC BY-SA **3.0** (attribution + ShareAlike; do **not** mis-cite as 4.0). `Offer` reuses GoodRelations | order lifecycle (from `OrderStatus` members: OrderProcessing→OrderInTransit→OrderDelivered / OrderPaymentDue / OrderCancelled / OrderReturned / OrderProblem / OrderPickupAvailable), payment-status (from `PaymentStatusType`), invoice/billing linkage — **leaf-level / generic** |
| **fintech** | **FIBO** (ontology) + **ISO 20022** (payments messaging) | FIBO: OWL legal-entity / party / instrument / contract model (FND, BE, FBC, SEC modules). ISO 20022: payment message definitions + External Code Sets (pacs.002 status ACSP/RJCT/PDNG) | FIBO **MIT** (open; "FIBO" is an EDM Council trademark). ISO 20022 message definitions / MDRs / XSD schemas / Data Dictionary **royalty-free** on iso20022.org (state you are not the official source); the multi-part ISO 20022 **standard PDFs are copyrighted and sold by ISO** | party / legal-entity & identifier patterns; payment/transaction status (accepted / pending / rejected-with-reason / settled / returned) |
| **healthcare** | **HL7 FHIR** resources (R5) | ~150 RESTful resources + per-resource status value-sets (Appointment/Task/Account.status); `Consent` (permit/deny by recipient role, action, purpose, time period) | **Open — CC0 1.0**. Caveats: CC0 covers HL7 copyright only — **not** the "FHIR"® trademark (use ® + required attribution sentence) and **not** referenced terminologies (SNOMED CT, LOINC, ICD carry their own licenses) | consent / data-permission (purpose, recipient role, action, time-bound scope, opt-in/out); reusable status-enum patterns |
| **insurance** | **ACORD** (data standards + Reference Architecture) | Policy / quote / application / claim / party / coverage; Product Model + Product Schema; ACORD XML + AL3 | **Membership / proprietary** — members-only / subscription; adopt structure **conceptually only**, do **not** redistribute ACORD schema text without entitlement | policy/agreement lifecycle (quote→bind→issue→endorse→renew→cancel); claim lifecycle; configurable Product Model pattern |
| **edtech** | **1EdTech** (LTI/QTI/Caliper) + **Ed-Fi** + **xAPI** | Tool launch & roles, assessment items/tests, learning-event telemetry, K-12 domain model | 1EdTech specs free to download, **certification gated** by membership; names (LTI®, QTI®, Caliper®, OneRoster®) trademarked. Ed-Fi Data Standard / API / ODS Apache-2.0. xAPI ADL edition Apache-2.0 (current formal edition **IEEE 9274.1.1-2023** is IEEE-copyright — cite the ADL Apache-2.0 text for redistribution) | activity/event telemetry (actor-action-object-context, from Caliper / xAPI actor-verb-object); assessment lifecycle; external-tool integration & roles; enrollment/registration |
| **cross-cutting: security** | **OWASP ASVS v5.0.0** | Testable security controls in chapters at verification levels L1/L2/L3 | **Open** — CC BY-SA **4.0** (v5.0; earlier 3.x/4.x were CC BY-SA 3.0) | AuthN/Session, Access Control, Input Validation, Data Protection/PII, Logging & Error Handling, Business-Logic abuse, API security — an **overlay on every functional dimension**; L1/L2/L3 → severity tiers |
| **cross-cutting: compliance** | already in §4.1 `compliance_refs[]` | PCI-DSS, HIPAA, GDPR | citations, not redistributed text | reuse the existing §4.1 `compliance_refs[]` field |

**Leaf value-sets** (payload/format constraints that belong with the consistency gate's payload/completeness rules in `spec-quality-gate-plan.md`, not with this engine's structural dimensions): ISO 4217 currency, ISO 3166 country/region, ISO 8601 datetime, ITU-T E.164 phone. For datetime, **cite IETF RFC 3339** (the freely redistributable ISO 8601 profile; note it allows `-00:00`, permits a space separator, and restricts hour to 00–23) rather than the copyrighted/DRM-protected ISO 8601 PDF. For phone, describe the factual E.164 convention (country code + national number, max 15 digits, `+` presentation per E.123) and **reference** the ITU-T Recommendation rather than relicensing its text. ISO 4217/3166 code lists are free to use; the packaged ISO collections and standard PDFs are paid.

#### Licensing / IP (the often-missed gate)

"Free to download / reference" is **not** "redistributable text." Tier every source before any text enters a pack:

- **Openly reusable (text may live in pack YAML with attribution):** schema.org (CC BY-SA **3.0** — do not mis-cite as 4.0), HL7 FHIR (CC0, minus the FHIR® trademark and referenced terminologies), FIBO (MIT), Ed-Fi (Apache-2.0), xAPI ADL edition (Apache-2.0), OWASP ASVS (CC BY-SA 4.0), ISO 20022 repository / MDRs / XSD schemas (royalty-free; must state you are not the official source), RFC 3339 (unlimited distribution under IETF Trust Legal Provisions).
- **Reference-only / non-modifiable / membership:** TM Forum spec PDFs (RAND — verbatim copy with notice OK, **no modification**; only the swagger/JSON code is Apache-2.0; conformance certification needs paid membership), ACORD (members-only — concepts only, no schema text), 1EdTech certification (membership; spec names trademarked; reference libraries ship without warranty).
- **Codes-free / spec-paid:** ISO 4217, ISO 3166, ISO 8601, ITU-T E.164 — the code lists / numbering conventions / format facts are free to use; the ISO/ITU standard documents are copyrighted and sold. Use the codes, cite RFC 3339 for datetime, reference (do not paste) the ISO/ITU PDFs.

**Rule:** a pack may use an external standard as **inspiration / reference** for probes and may cite it in `source` and the existing §4.1 `compliance_refs[]`, but must **not** copy copyrighted or non-modifiable standard text into the YAML. As an **additive extension to the §4.1 `DomainDimension` schema** (which today carries only `key`, `title`, `why_it_matters`, `category`, `default_severity`, `compliance_refs[]`, `probes[]`), seeded dimensions should record provenance via three new fields — **`source` + `source_version` + `license`** — for audit and for scoped re-challenge (see versioning below).

#### The seeding pipeline

Mirrors the §4.3 challenge flow and the same advisory→human-confirm posture the LLM uses everywhere:

1. **Select source** for a pack slug per the catalog above; record its `source_version` and `license`.
2. **Extract (LLM-assisted)** candidate `DomainDimension`s + `probes[]` from the standard's structure (e.g. enum members → state-machine probes, actor-verb-object telemetry patterns), mapped onto the existing §4.1 schema. The probe *text* is our paraphrase — never copied standard text. **Advisory only.**
3. **Dedup** against the pack's existing hand-authored dimensions, **reusing the §4.3 similarity technique** (`dimension_key`+probe with the semantic-similarity backstop) so seeding doesn't duplicate existing coverage. This applies the §4.3 method at pack-authoring time rather than running the §4.3 runtime loop itself.
4. **Human curation** (the accountability step): relevance prune, severity calibration, attach `compliance_refs[]`. Until this happens the dimension is advisory and **cannot influence the gate**.
5. **Emit versioned pack YAML** with per-dimension provenance (`source` / `source_version` / `license`); the §4.1 `version` bump that results triggers re-challenge of specs scored against the prior version.
6. **Pack human-verification before gating** (§6 q2 pack-governance, scoped to the **pack**): a pack cannot hard-gate (§4.6) until the pack-level `verified_by_human` bar is met — exactly as for hand-authored packs. This remains an open question in §6, not a settled per-dimension field.

Illustrative seeded dimension (note the additive provenance fields; the per-dimension shape otherwise matches the §4.1 schema exactly, and gating readiness lives at the **pack** level, not here):

```yaml
# apps/api/app/domain_packs/telecom.yaml  (excerpt)
dimensions:
  - key: service.suspension
    title: Service suspension & resume lifecycle
    why_it_matters: >
      Non-pay / hold / reactivation is a first-class state in CSP ordering;
      omitting it leaves dunning, grace, and entitlement reconciliation undefined.
    category: functional
    default_severity: high          # seeded dims start high/medium, not critical
    compliance_refs: []
    # --- additive provenance extension to the §4.1 schema ---
    source: TM Forum TMF641 Service Ordering / SID Service domain
    source_version: "TMF641 v4.1.0"
    license: "TM Forum RAND (referenced, not copied); swagger Apache-2.0"
    probes:
      - "Is there an explicit suspended state distinct from terminated?"
      - "On suspend, what happens to active entitlement and any grace window?"
      - "Is resume idempotent and does it restore prior service_instance state?"
      - "Is partial / item-level suspension modelled, or only whole-account?"
```

Pack-level gating readiness (the §6 q2 open question) is tracked on the `DomainPack`, not on each dimension:

```yaml
# apps/api/app/domain_packs/telecom.yaml  (pack header — illustrative)
slug: telecom
version: "0.3.0"
verified_by_human: false           # §6 q2: pack cannot hard-gate (§4.6) until true
```

#### False-positive control

External standards **over-generate** irrelevant requirements (schema.org `Order` carries fields meaningless to an ISP `booking` — `OrderPickupAvailable`, parcel delivery, etc.). Mitigations, layered:

- **Curate to domain relevance** (pipeline step 4) — prune what doesn't apply.
- **Calibrate severity** — most seeded dimensions start `high`/`medium`, **not `critical`**, so they cannot block at the §4.6 critical-only gate before a human elevates them.
- **Advisory-first rollout** — a seeded dimension is non-gating until curated, and its pack is non-gating until the pack-level `verified_by_human` bar is met (§6 q2); ungated by construction.
- **Dedup** against existing dimensions (step 3, via the §4.3 similarity technique) avoids double-counting hand-authored coverage.
- The existing **§4.3 convergence / dedup loop** absorbs residual churn at challenge time.

#### Worked examples (against the reference specs)

The point in both: the external rubric **did not define our model** — it asked *"a complete X usually also handles Y; do you?"*

**(a) Booking flow (K0–K6) vs a standard order lifecycle** — seed from schema.org `OrderStatus` and TMF622 Product Ordering. A standard order lifecycle carries cancelled, returned/refund, problem, and suspension states, plus partial/item-level states. Challenged against the booking spec, the engine surfaces **missing cancellation flow, refund-on-failure, suspension, and partial-state handling** — adjacent to the booking spec's already-known event/state-machine gaps (e.g. the unregistered `BOOKING_FEE_PAID` event, **REC-K1**, and the K0/K5 `service_instance_id` minting-order handoff, **REC-L17**). We keep `booking` / `service_instance`; the rubric only flags the holes, in our vocabulary.

**(b) Identity / customer (L0–L11) vs a standard party/customer model** — seed from TM Forum Party (TMF632) and FHIR `Consent`. A complete party model captures consent (purpose / recipient role / time-bound scope), minimises PII, and reconciles duplicate or changed-identity customers. Challenged against the login spec, the engine surfaces **missing consent capture, PII minimisation, and customer merge / reconciliation handling** — adjacent to the login spec's known identity-payload and handoff gaps (the `phone_number` vs `phone_number_hash` payload divergence, **REC-L9**, and the L11→K0 contract missing `customer_id` + `resolution_outcome`, **REC-L17**). Again the rubric asks the completeness question; it does not impose `Party` as our type.

#### Versioning & staleness

An external source bump propagates through the same machinery as everything else:

- **`source_version` bump on a seeded dimension** → **bump the pack `version`** (reuse §4.1 version semantics — a version bump triggers re-challenge of specs scored against the old version).
- Pack-version bump → **re-challenge specs scored against the old version** (reuse §4.6, whose staleness paragraph anchors a run to `revision_id` / `pack_versions` and marks it stale when the inputs change).
- **`source_version` on each dimension is the anchor**: it lets the engine tell *which* seeded dimensions a source update actually changed, so re-challenge can be scoped rather than wholesale.

#### Open decisions (add to §6 themes)

1. **Authoritative source per domain** — which standard(s) own each pack when several overlap (e.g. fintech FIBO vs ISO 20022; telecom SID vs Open APIs).
2. **Licensing posture** — reference-only vs deeper adoption per source; a per-pack license budget for membership standards (TM Forum, ACORD).
3. **Stricter verification for seeded dimensions** — **extends §6 q2 (pack governance)**: do externally-seeded dimensions warrant a higher `verified_by_human` bar than hand-authored ones before their pack may gate (§4.6)? Frame as a refinement of the existing q2, not a wholly new question.
4. **Auto-refresh cadence** — when a standard publishes a new version, how often we re-extract and re-curate (manual vs scheduled).
5. **Standard-vs-doctrine conflict** — when an external standard contradicts the company's own doctrine, **company doctrine wins** (same precedence as the prohibited-vocab rule in `spec-quality-gate-plan.md`); a seeded dimension is dropped or down-ranked, never allowed to override house rules.

## 5. Phasing

| Phase | Bead | Scope |
|---|---|---|
| Design decisions | `*.1` (P0) | Resolve open questions (§6) before Phase 0. |
| Phase 0 | `*.2` (P1) | LLM client service + config; `DomainPack`/dimension/probe model + seed YAML loader; seed ecommerce + fintech packs. |
| Phase 1 | `*.3` (P1) | Single-pass critique: classify domain, one challenge call, store `SpecFinding`s, list endpoint + findings panel. Validates reasoning quality. |
| Phase 2 | `*.4` (P1) | Convergence loop (multi-round, dedup, second-order, termination) + `SpecChallengeRun` + async job + run-status endpoint. |
| Phase 3 | `*.5` (P1) | Hard gate: approval-time critical block + `no_unresolved_critical_findings` gate condition + waive (human) flow + staleness/re-run on spec change. |
| Phase 4 | `*.6` (P2) | accept→AC automation, more packs (healthcare/insurance/edtech), pack human-verification, packs as retrievable context units. |

## 6. Open questions (resolve in the design-decisions bead)

1. **Severity → block threshold**: critical-only block (chosen) — but who sets a probe's
   severity, and can a repo re-tune it per pack?
2. **Pack governance**: who authors/edits packs in-product, and does a pack need
   human-verification (`verified_by_human`) before it can *gate*?
3. **Model & cost ceiling**: default model per step, max_rounds, per-run token budget, and
   whether runs are rate-limited / queued.
4. **Multi-domain specs**: union of packs vs. a primary pack; how findings from several
   packs are de-duplicated.
5. **Re-challenge triggers**: on every revision, on submit-for-review only, or manual —
   and what marks an existing run stale.
6. **Waiver durability**: does a waived critical finding stay waived across re-runs, or must
   it be re-waived when the spec changes materially?

## 7. File-by-file change map (forward-looking)

| Area | File | Change |
|---|---|---|
| LLM client | `apps/api/app/services/llm.py` | new — Anthropic client, structured output, budgeting |
| Domain packs | `apps/api/app/domain_packs/*.yaml`, `app/models/domain_pack.py`, loader | new |
| Findings | `apps/api/app/models/spec_finding.py` (`SpecChallengeRun`, `SpecFinding`) | new |
| Engine | `apps/api/app/services/reasoning_engine.py` | new — the loop |
| API | `apps/api/app/api/documents.py` (challenge/findings routes + approval gate) | extend |
| Gate | `apps/api/app/services/gate_checker.py` | add `no_unresolved_critical_findings` |
| Schema | `apps/api/sql/manual/<date>_add_reasoning_engine.sql` | idempotent ALTER/CREATE (create_all won't ALTER existing tables — see the dev-DB memory) |
| UI | `apps/web/.../docs/[docId]/` editor + findings panel | extend |

> Schema note: per `dev-postgres-db-has-no-alembic-version-table`, any column added to an
> existing table needs an idempotent `ADD COLUMN IF NOT EXISTS` file under `sql/manual/`;
> new enums need explicit `postgresql.ENUM(..., create_type=...)` to dodge the double-create.
