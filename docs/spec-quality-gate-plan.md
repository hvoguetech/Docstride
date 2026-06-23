# Spec Quality Gate — Design & Plan

Status: **design** (no code yet). Companion to `spec-gate-and-lock-plan.md`,
`domain-reasoning-engine-plan.md`, and `rework-diagnostics-plan.md`, under the Context
Supply Chain epic (`cxo`).

## 1. Problem / Goal

We let humans approve specs and the reasoning engine (`domain-reasoning-engine-plan.md`)
attack each spec for *domain adequacy*. Neither catches the failure mode that actually
breaks codegen at our scale: **a fleet of specs that each look fine alone but contradict
one another.** The `login` spec cites `CUSTOMER_REENTRY_INITIATED` at ESR `v2.1`; the
`booking` spec cites the same event at `v2.3`. `login` L11 *provides* a handoff; `booking`
K0 *requires* a strictly larger payload. `CUSTOMER_CREATED` carries `phone_number` in one
section and `phone_number_hash` in another. `BOOKING_FEE_PAID` is consumed but never
registered as emitted. None of these is visible inside a single document, and none is a
"missing acceptance criterion" — so today they all sail through to `agent_ready` and the
agent inherits a contradiction.

**Goal:** a pre-codegen **quality gate** that a spec must pass before it can reach
`agent_ready` / be closed / go to codegen, verifying that the spec corpus:

1. does **not conflict** across documents (shared key, divergent value);
2. does **not use different terms** for the same concept (synonym drift);
3. does **not use different payloads** for the same event;
4. has a **correct state machine** (reachable states, typed terminals, no dangling refs, complete handoffs);
5. is **complete** (every event has an emitter, payload, and an obligated consumer; every term/param defined);
6. is **internally consistent** (the same entity used consistently within one document).

The gate is **enforced, not advisory** — it slots into the existing readiness lifecycle
(`SpecReadiness`, `apps/api/app/models/document.py:21`) at the same two enforcement points
the lock plan already uses: the claim front door and the close back door.

### Why not a knowledge-graph tool (Graphiti / Cognee)?

The obvious reach is "load every spec into a knowledge graph and query for
contradictions." It is the **wrong engine**, on four counts:

| Property we need | Knowledge-graph tool | Why it fails the gate |
|---|---|---|
| **Deterministic** findings (same input → same blockers) | ❌ LLM-extracted graph, non-deterministic | A gate that flips its verdict between runs cannot block a transition |
| **Precision** (a false block stalls real work) | ❌ recall-oriented (built to *retrieve*, not to *adjudicate*) | We want few, true findings, not broad recall |
| Source of truth = the **prose**, graph = index | ❌ graph-as-truth | The spec stays the artifact humans own; the graph must never become a second truth |
| **Cross-source linkage** (Payment OS `==` Payment SERVICE) | ❌ entity resolution normalizes mentions *within ingested text*, explicitly **not** cross-document linkage | This is the exact problem we must solve — and the one their "entity resolution" does **not** |

The last row is decisive: the marketed "entity resolution" collapses surface variants
*inside one ingested chunk*; it does **not** assert that `Payment OS` in `login` is the
same actor as `Payment SERVICE` in `booking`. That cross-document identity is the whole
job. The graph is, at most, a **thin `ltree` read-index over our own IR** for impact
analysis (§4.3) — never the adjudicator.

### Why DIY (and not Splink / Zingg)?

Record-linkage tools (Splink, Zingg) are the *right category* for synonym discovery —
probabilistic field comparison + clustering is exactly synonym resolution. But they are
**oversized** for our scale: ≤30 specs yields a few hundred single-field labels (actor
names, event names, param ids). Standing up an EM-trained linkage pipeline for hundreds of
one-column strings is more operational surface than the problem warrants. **DIY
fuzzy + embedding-candidate + human-confirm** wins here, and folds cleanly into the
human-confirm queue we already need for extraction (§5).

> Scale note: this entire plan is sized for **≤30 specs**. The datastore is
> **Postgres + the already-enabled `ltree` extension only** (`database.py:55`,
> `001_initial_schema.py:24`). **No** Neo4j, **no** FalkorDB, **no** pgvector, **no** new
> datastore. pgvector is not installed; embedding candidate-gen for synonyms (§5) runs
> out-of-band and writes only confidence scores, never a vector column.

## 2. Core thesis: split the system at the extraction/checking seam

The single most important decision in this plan:

> **EXTRACTION** (prose → typed claims) is **LLM and fuzzy.**
> **CHECKING** (claims vs claims) is **deterministic and reproducible.**

```
  PROSE          fuzzy / LLM            IR (typed claims)      deterministic
  ┌──────┐   ┌────────────────────┐   ┌──────────────────┐   ┌─────────────┐
  │ spec │──▶│ extract + cite span │──▶│ human-confirmed  │──▶│ check       │──▶ findings
  │ docs │   │ + confidence + map  │   │ structured model │   │ catalog     │   (reproducible)
  └──────┘   └────────────────────┘   └──────────────────┘   └─────────────┘
              └── the ONLY fuzzy step ──┘ └────── identical IR ⇒ identical findings ──────┘
```

### The honest determinism boundary

The gate's guarantee is **not** "the prose is provably correct," and it is **not**
"deterministic end-to-end." It is, exactly:

> **All blocking checks pass over a HUMAN-CONFIRMED, EVIDENCE-ANCHORED extraction.**

Same IR always yields the same findings. Only **extraction** is fuzzy, and that fuzziness
is fenced by three things (detailed in §5): every extracted fact must cite a **verbatim
source span re-verified as a substring of the doc** (hallucinations rejected at the door);
low-confidence and new-entity units route to a **human-confirm queue**; and the gate
**will not certify past any unconfirmed unit.** We are honest that a fact the extractor
*never produced* cannot be checked — extraction recall is the residual risk, mitigated by
self-consistency (§5) and surfaced, never hidden.

This seam is what makes the difference from the reasoning engine: the reasoning engine
*reasons* (LLM end-to-end, advisory-leaning, adequacy). This gate *adjudicates* (LLM only
to read; deterministic to judge; blocking).

## 3. End-to-end pipeline

| # | Stage | Actor | Output | Determinism |
|---|---|---|---|---|
| 1 | Author writes prose (unchanged — "reverse-extract forever") | human/agent | `Document` revision | n/a |
| 2 | LLM extracts → IR; **every fact cites a verbatim span re-verified as a substring**; reject non-substring (hallucination); attach `extraction_confidence` + a **proposed canonical mapping kept separate from the verbatim surface** | agent (LLM) | `ir_unit` / `ir_attr` / `ir_edge` (provisional) | fuzzy |
| 3 | Low-confidence or new-entity units → **human-confirm queue**; the gate will not certify past unconfirmed units | human | confirmed IR | human |
| 4 | Deterministic **check catalog** runs over **CONFIRMED** IR | system | `ir_finding` rows | **deterministic** |
| 5 | Findings → `DocumentComment(resolved=false)` + `DocumentReview(CHANGES_REQUESTED)` + a beads audit event | system | review surface + audit | deterministic |
| 6 | **QUALITY GATE** — spec cannot reach `agent_ready` / be closed / go to codegen while any **blocking** finding or **unconfirmed** unit exists | gate | allow / block | deterministic |
| 7 | The confirmed **IR digest** is the codegen input — generation is a deterministic transform of the **ratified structured model**, not the prose; the **artifacts** faithfully reflect the certified IR (this bounds *fidelity to the IR*, not system correctness — see §2) | codegen | typed schemas, state machine, stubs | deterministic transform of IR |

Authors never see the IR unless a finding bounces back as a comment. The structured model
is **reverse-extracted forever**; the human contract is "approve the extraction," never
"author a model."

## 4. IR schema (Postgres; `ltree` only)

Concise SQL-ish skeleton. `value_norm` is the **one** place canonicalization lives;
`value_json` always preserves the verbatim surface so a discrepancy is **never erased**.

### 4.1 `ir_unit` — one typed claim, anchored to a span

```
ir_unit
  id
  document_id, revision_id        # bitemporal anchor; ties the unit to the prose it came from
  workspace_id, repository_id     # scope (mirrors context_assembly.scope_filter)
  kind                            # event | state | transition | param | doctrine_term
                                  # | rec | version_stamp | registry_ref | vocab_rule
                                  # | handoff | enum_value
  key            citext           # NATURAL JOIN KEY across docs (case-insensitive surface id)
  concept_id                      # canonical identity (FK -> concept_alias.concept_id)
  path           ltree            # read-index path for impact traversal (§4.3), NOT truth
  span_ref                        # char offsets into revision content_text (re-verified substring)
  raw_hash                        # hash of the verbatim span; staleness/idempotency anchor
  extraction_confidence  numeric  # 0..1 — the EXTRACTOR's self-rating, NOT a human sign-off
  confirmation_status             # open | confirmed | rejected  (default 'open')
                                  # the gate's central blocking field: a human's verdict on
                                  # this unit, distinct from extraction_confidence (§5, §7.1)
  confirmed_by   -> User          # who confirmed/rejected (nullable until acted on)
  confirmed_at                    # nullable; set when confirmation_status leaves 'open'
  valid_from, valid_to            # bitemporal
  unique (document_id, kind, key, valid_from)
```

`confirmation_status` is the single most load-bearing field in this schema: it is the
column §7.1's deterministic gate condition queries. `extraction_confidence` is *only* the
extractor's own number (it routes a unit toward the human-confirm queue, §5); it is
**never** read as "a human confirmed this." A unit is **confirmed** only when a human moves
`confirmation_status` to `confirmed` — exactly parallel to `concept_alias.verified_by_human`
(§4.5), which governs aliases the same way `confirmation_status` governs units. "Unconfirmed"
throughout this doc ≝ `confirmation_status != confirmed`.

> Schema note (terminal typing): a state unit's terminal classification is not a separate
> `kind`; it is carried as an `ir_attr` on the `kind = state` unit — `name = 'terminal_type'`,
> `value_norm ∈ {okTerm, dropTerm, handoff}` (absent ⇒ non-terminal). This is the concrete
> column the §6 req-4 terminal-typing check and the §8 codegen artifact both read.

### 4.2 `ir_attr` — attributes, with surface AND canonical kept distinct

```
ir_attr
  unit_id  -> ir_unit
  name
  value_json     RAW            # the verbatim surface form, NEVER overwritten (e.g. "Payment OS", "v2.1")
  value_norm     CANONICAL      # the ONE canonicalization site: version-family, OS alias,
                                # param namespacing. Discrepancy checks compare value_norm.
  fingerprint                   # stable hash of (name, value_norm) for idempotent diffing
```

### 4.3 `ir_edge` — a traversable index over the IR (NOT a second source of truth)

```
ir_edge
  src, dst   -> ir_unit
  rel        # emits | consumes | references | governed_by | handoff_to
             # | renamed_to | conflicts_with | grounded_in
  props      json
  valid_from, valid_to          # bitemporal
```

`ir_edge` + `ir_unit.path` (`ltree`) is the thin read-index for impact analysis: "what
breaks if `CUSTOMER_REENTRY_INITIATED` changes?" It is derived from `ir_unit`/`ir_attr`
and rebuilt on re-extraction. **The checks read `ir_unit`/`ir_attr`; the graph is for
traversal only.** This is the *only* form a "knowledge graph" takes here.

### 4.4 `ir_finding` — the deterministic verdict, idempotent

```
ir_finding
  rule_id, rule_version   semver      # ships with a version so a re-run is comparable
  discrepancy_class                   # conflict | synonym | payload | state_machine
                                      # | completeness | intra_doc
  tier                                # T1 | T2 | T3
  severity                # advisory | blocking
  status                  # open | resolved | waived | stale
  left_unit, left_doc                 # the two sides of the discrepancy
  right_unit, right_doc
  key
  message
  evidence_json                       # the verbatim quotes from BOTH spans (so a human can adjudicate)
  waiver_id           -> waiver       # owner + reason + TTL (§6)
  unique (rule_id, key, left_doc, right_doc)   # idempotent: re-running never duplicates
```

### 4.5 Registries (seeded by human + LLM candidate proposals)

```
actors.yaml          # canonical actor + aliases[] + ruling (e.g. Payment OS == Payment SERVICE)
terms / glossary     # canonical doctrine terms + definitions
concept_alias
  concept_id
  surface                          # the variant string
  source       # deterministic | semantic | human   (how the alias was discovered)
  confidence   numeric
  verified_by_human  bool          # an UNconfirmed alias may NEVER silence a deterministic finding (§9)
```

## 5. Prose guardrails (the crux)

These are what make a *prose* spec gate-worthy. Each is load-bearing.

- **Evidence-anchored extraction + substring re-verification — rule #1.** Every `ir_unit`
  and `ir_attr` carries a `span_ref`, and extraction **re-verifies the cited span is a
  literal substring** of the revision's `content_text` before the unit is admitted. A fact
  the LLM cannot ground in verbatim text is **rejected as a hallucination**, not stored.
  This is the single rule that lets us trust the IR enough to block on it.
- **`extraction_confidence` + human-confirm queue.** `accountability-sits-with-humans`
  applied to *extraction*: low-confidence and new-entity units do not auto-enter the
  checked corpus. The gate **will not certify past an unconfirmed unit** — same posture as
  `approve_spec` refusing on an unresolved `DocumentComment` (`documents.py:1891`).
- **Glossary / ontology priming.** Feed the canonical registry (`actors.yaml`, glossary)
  **into the extractor as the target schema**, so the LLM normalizes on the way in and
  synonym drift collapses *at extraction time* rather than being caught downstream. **But
  priming must NEVER overwrite the surface with the canonical** — the extractor records
  **both** `value_json` (verbatim surface) **and** `value_norm` (proposed canonical). If
  priming silently rewrote `Payment SERVICE` → `Payment OS`, we would *erase the very
  discrepancy* the gate exists to find. Priming proposes; `value_json` preserves.
- **Two-pass / self-consistency.** Run extraction twice; units **unstable across passes**
  (different `value_norm`, different `key`, present-in-one-absent-in-other) are flagged for
  human review. This is the mitigation for the extraction-recall residual risk named in §2.
- **Determinism boundary statement (explicit).** Restated for the record: *findings are
  deterministic over the confirmed IR; the IR's faithfulness to the prose is bounded by
  extraction and underwritten by span re-verification + human confirmation.* We do not
  claim more.

## 6. Check catalog

Tiers: **T1** = pure deterministic comparison over IR · **T2** = structured schema-diff
(payloads/param sets) · **T3** = LLM-assisted **advisory** (semantic/temporal drift,
candidate-gen) — T3 never blocks. Examples are drawn from the two reference specs,
`login` (L0–L11) and `booking` (K0–K6).

| Req | Discrepancy class | Tier | Sample check (over CONFIRMED IR) | Real example (login/booking) |
|---|---|---|---|---|
| **1 — Conflict** | shared-key divergence | **T1** | Per `(subject key, attribute)` across docs, count distinct `value_norm`; `> 1` ⇒ flag | `CUSTOMER_REENTRY_INITIATED` cites ESR `v2.1` (login) vs `v2.3` (booking) → version conflict |
| **2 — Same term, different words** | synonym / role-slot | **T1** (+T3 candidate-gen) | Vocabulary consistency vs `actors.yaml` + glossary; **role-slot rule**: same `(subject, role)` with multiple distinct fillers; + unregistered-token lint | `BOOKING_FEE_PAID` emitter = `Payment OS` vs `Payment SERVICE` (same role, two fillers) |
| **3 — Same event, different payload** | payload schema-diff | **T2** | Per event `key`, json-schema-diff over payload field sets (sorted keys, explicit `required`, normalized types) | `CUSTOMER_CREATED` carries `phone_number` vs `phone_number_hash` (REC-L9) |
| **4 — State machine** | state_machine | **T1** | Every transition target state exists; no unreachable/orphan states; every terminal state carries a `terminal_type` attr ∈ {`okTerm`,`dropTerm`,`handoff`} (per §4.1 schema note); no dangling event refs; producer/consumer handoff completeness; partition-key sanity | `BOOKING_FEE_PAID` referenced but unregistered (REC-K1); L11 *provides* vs K0 *requires* → missing `customer_id` + `resolution_outcome` (REC-L17); obligation events keyed `customer_id` consumed at K0 but `service_instance_id` not minted until K5 |
| **5 — Completeness** | completeness | **T1** | Every event has emitter + payload + ≥1 consumer with an obligation; every non-terminal state has an exit; every term/param/doctrine id referenced is defined; version-stamp present | a `consumes` edge with no matching `emits`; a referenced doctrine term absent from the glossary |
| **6 — Intra-doc consistency** | intra_doc | **T1 / T2** | Same entity used consistently within one doc; param-id collision across registries | `CP-CM-01..04` mean different things in SPR vs CM OS §19 (REC-L14) |

Notes on the harder rows:

- **Role-slot (req 2)** is *exact given the registry* — it is a deterministic comparison;
  the registry is what is seeded by human + LLM candidate proposals (T3). T3 only
  *proposes* aliases; a human confirms (`concept_alias.verified_by_human`). An unconfirmed
  alias may never silence a deterministic finding (§9).
- **Handoff completeness (req 4)** is the cross-document producer/consumer diff: L11's
  provided payload must be a superset of K0's required payload; the gap (`customer_id`,
  `resolution_outcome`) becomes REC-L17. This is the contract that becomes a *generated
  artifact* at codegen (§7).
- **Partition-key sanity (req 4)** catches a real ordering bug: K0 consumes events
  partitioned on `customer_id`, but `service_instance_id` is not minted until K5 — a key
  that is referenced before it exists.

## 7. Governance / gate wiring

The gate composes the **existing** enforcement machinery (`spec-gate-and-lock-plan.md`)
rather than adding a parallel one. All symbols below are verified in-repo.

### 7.1 New gate condition

- Add `no_cross_spec_discrepancies` to `GateChecker._check_condition`
  (`apps/api/app/services/gate_checker.py:89`). The dispatch is **additive and safe**:
  unknown condition types currently `return {passed: True}`, so adding the `elif` + one
  `_check_*` method cannot regress existing gates. The method blocks iff, for a linked
  spec, either (a) any `ir_finding` has `severity = blocking` and `status = open`, or
  (b) any `ir_unit` has `confirmation_status != confirmed` (the field added in §4.1). Both
  are single deterministic predicates over the IR — no LLM at gate time.
- Register it in the public picker `AVAILABLE_CONDITIONS` (`apps/api/app/api/gates.py:22`)
  so repos can bind it to a `TransitionGate` row. (This also starts closing the known gap
  where `gates.py` omits the spec conditions the checker already supports.)

### 7.2 Unbypassable floor (close back door)

- Add `no_cross_spec_discrepancies` to `BASELINE_CONDITIONS`
  (`gate_checker.py:22`) for `closed`/`completed`, so it fires **even with no configured
  `TransitionGate` row** — but only when `_has_spec_with_criteria` (`gate_checker.py:278`)
  is true, i.e. the issue actually has a spec. Non-spec issues remain unaffected.
- It runs **inside the `issues.py` PATCH transaction** (`update_issue`, `issues.py:500`):
  `gate_checker.check_transition` is called at `issues.py:604`; on block the whole PATCH is
  `db.rollback()`'d (`issues.py:606`) and HTTP 409 is raised. The gate runs *inside the
  rollback*, so a blocked close persists nothing.

### 7.3 Primary lifecycle gate (claim front door)

- Block `in_review → agent_ready` in `approve_spec` (`documents.py:1873`), alongside the
  existing unresolved-`DocumentComment` refusal (`documents.py:1891`). Since findings
  *are* surfaced as `DocumentComment(resolved=false)` (§3 step 5), this reuses the exact
  mechanism `approve_spec` already enforces — a blocking finding is, by construction, an
  unresolved comment.
- And the `claim_issue` readiness gate (`agent.py:545`, HTTP 423): a spec that approved
  before a *new* discrepancy was introduced is still caught here, because the gate also
  asserts freshness (§7.5).

### 7.4 Defense-in-depth (agent close path)

- Add a check to `spec_transactions.pre_close_check` (`spec_transactions.py:403`), reached
  by the agent-facing `GET /agent/pre-close-check` (`agent.py:469`). This mirrors the
  Postgres back-door gate on the Dolt/bead-metadata path so an agent closing via its own
  endpoint hits the same wall. (Noting the known caveat: the two paths read different AC
  sources — this check reads the IR, which is single-sourced, sidestepping that split.)

### 7.5 Freshness assertion (closes the TOCTOU window)

Refuse to certify if the document's `current_revision_id` (`document.py:155`, a UUID
pointer — **not** a timestamp) **differs from** the revision the IR was extracted against
(`ir_unit.revision_id`), or if any unit's `raw_hash` no longer matches its current span.
This is an **identity / hash** staleness check, not a temporal comparison: a mismatch on
either means the prose has moved on from the certified IR. (If true temporal ordering is
ever wanted instead, `DocumentRevision.created_at` (`document.py:340`) /
`revision_number` (`document.py:309`) are available — confirm at build time.) This closes
the window where a spec is edited *after* it passed the gate but *before* it is claimed
or closed.

> Honesty note (implementation): the in-process `event_bus` (`event_bus.py:26`)
> **swallows handler exceptions** (`event_bus.py:35`) and is not durable or cross-process.
> So `event_bus` drives only the **advisory async recompute** of the IR (§7.6); the
> **blocking** gate is the synchronous freshness assertion above — it never depends on an
> event firing. If extraction is stale, the gate blocks regardless of whether any event
> was delivered.

### 7.6 Ingestion trigger

- Compile/refresh IR at the `chunking.reindex_document` (`chunking.py:75`) choke points —
  `create_document` (`documents.py:156`), `create_revision` (`documents.py:616`),
  `revert_document` (`documents.py:715`) — the same points that already rebuild retrieval
  chunks.
- Async re-check on `event_bus` `document_revised` (emitted at `documents.py:672`),
  best-effort, advisory only (per the honesty note above).

### 7.7 Severity staging + waivers

Every rule **ships `advisory`** first. We diff what each rule lights up across the live
corpus, then **flip select rules to `blocking`** once the false-positive rate is known.
`ir_finding.severity` carries the stage; `rule_version` (semver) makes a flip auditable.
A `waiver_id` = **owner + reason + TTL** lets a human accept a known, justified
divergence — but a waiver is human-only and time-boxed, never a silent suppression.

## 8. Codegen handoff

The same artifact that passed the gate **generates the code.** Codegen consumes the
**ratified IR digest**, never the prose — so the generated **artifacts faithfully reflect
the IR the gate certified.** This is a *fidelity* claim about the artifacts, not a
correctness claim about the resulting system: the §2 boundary still governs (the gate
proves the IR is internally consistent and human-confirmed, not that the implemented
system is provably correct). Generated artifacts:

- **Typed event schemas** — one per `kind = event` unit, fields from its `value_norm`
  payload set (the same field sets req 3 diffed).
- **The state machine** — states, typed terminals (from each state unit's `terminal_type`
  attr, §4.1), and transitions from `kind in {state, transition}` (the same graph req 4
  validated).
- **Enums** — from `kind = enum_value` units.
- **Per-transition stubs** — one stub per validated transition.
- **The L11 → K0 handoff contract** — the producer/consumer payload contract proven
  complete in §6 (req 4), emitted as the typed interface between the two specs.

## 9. Open decisions (human-owned)

1. **Authority order when two sources contend for a contract HEAD.** When `login` and
   `booking` disagree on a shared contract, who wins? Reuse
   `Document.verified_by_human` (`document.py:254`) / `authored_by_type`
   (`document.py:236`) precedence, or a new explicit ordering? (Both fields exist;
   confirm the precedence semantics at build time.)
2. **Alias seeding.** Curated-from-changelogs vs LLM-proposed-then-confirmed. **Locked
   rule:** an *unconfirmed* alias may **never** silence a deterministic finding
   (`concept_alias.verified_by_human` gates suppression). The open part is the seeding
   *policy*, not that rule.
3. **Param-key namespacing.** Global ids, or `(registry, id)` scoped? This is the
   `CP-CM-01..04` collision (REC-L14): are param ids globally unique, or unique within a
   registry?
4. **Severity rollout governance + waiver policy.** Who authorizes an `advisory → blocking`
   flip per rule, and what are the waiver TTL/owner defaults?
5. **Low-confidence free-prose specs: blocking or advisory?** If a spec's extraction
   confidence is low across the board (genuinely unstructured prose), does the gate
   **block** (forcing confirmation) or run **advisory-only** for that doc? Trades safety
   against author friction.

## 10. Phasing / rollout

Each phase ships standalone value; the IR and the deterministic linter precede any
governance teeth, so we earn trust before we block.

| Phase | Scope | Why now |
|---|---|---|
| **P1 — IR + linter** | `ir_unit`/`ir_attr`/`ir_edge`/`ir_finding` tables; a parser/extractor producing IR for the two reference specs **as fixtures**; ~6 **T1** rules as a **CLI / advisory linter** | Reproduces the *known* conflict list (`v2.1` vs `v2.3`, REC-L9/L17/K1/L14) with **zero** gate risk — proves the deterministic core on a fixed IR before any prose-extraction uncertainty enters |
| **P2 — Gate wiring** | Wire `ir_finding`s into the gate machinery (§7.1–7.4); flip **select** rules to `blocking` with **staging + waivers** (§7.7) | Turns the proven linter into enforcement, gated by the staging discipline so the first block is a rule we already trust |
| **P3 — Schema-diff + graph + registries** | **T2** json-schema-diff (req 3); `ltree` impact traversal over `ir_edge` (§4.3); `actors.yaml` / glossary registries with **T3 candidate-gen** | Adds the payload and synonym dimensions once the keyed-conflict core is enforced; the registry is the seam req 2 leans on |
| **P4 — Robust extractor + T3 judge** | Production prose LLM extractor (**evidence-anchored**, §5); **T3 async advisory judge** for semantic/temporal drift | Replaces fixtures with live extraction and adds the fuzzy-but-advisory layer — e.g. an A8-class drift firing on *OTP-time* vs `INSTALL_COMPLETED` — without ever putting fuzzy output on the blocking path |

## 11. Acceptance criteria (feature-level)

- A spec corpus with a shared-key conflict (`CUSTOMER_REENTRY_INITIATED` at `v2.1` vs
  `v2.3`) yields a `blocking` `ir_finding` and the issue **cannot** reach `agent_ready`
  (gate enforced, not advisory).
- Re-running the check catalog over an **unchanged confirmed IR** produces the **identical**
  finding set — determinism is testable.
- Every `ir_unit` and `ir_attr` carries a `span_ref` that is a **verified substring** of
  its revision; an extracted fact that fails substring re-verification is **rejected**, not
  stored.
- The gate **refuses to certify** while any linked `ir_unit` has
  `confirmation_status != confirmed`, or any linked `ir_finding` is `open` + `blocking`;
  on a blocked close, the `issues.py` PATCH is **rolled back** and nothing persists.
- A spec edited after passing the gate — its `current_revision_id` no longer equal to the
  IR's `ir_unit.revision_id`, or a unit `raw_hash` no longer matching its span — is
  **blocked** by the freshness assertion (an identity/hash check), independent of any
  `event_bus` delivery.
- An **unconfirmed** alias can **never** suppress a deterministic finding; only a
  human-confirmed alias or a human-owned, TTL-bounded waiver can.
- Codegen consumes the **ratified IR digest**, not the prose; the L11 → K0 handoff contract
  is generated from the IR that passed req 4.