# Competitive Landscape — Is anyone else doing "this"?

> **Status:** Market scan (June 2026), grounded in public sources. The question this answers:
> is any platform in the world building what we are — an **issue tracker that is also a governed
> context supply chain for agents, with a structural human-accountability gate**?
>
> **Verdict:** Pieces of it exist everywhere. The **integrated whole does not** appear to exist in
> any single shipping product. The market is converging toward it from three directions, but each
> incumbent owns exactly one pillar. Our differentiated bet is the **seam** where all three meet.

---

## 1. The "this" — what we are actually building

Three pillars, fused into one product where the **unit of work (issue / release)** is the substrate:

1. **Context supply chain.** A canonical taxonomy of context types
   (`durable_knowledge | decision | working_state | transcript`); provenance and freshness as
   first-class metadata (author type, source session, `derived_from`, confidence,
   `verified_by_human`, status `active/superseded/deprecated`, TTL, supersede link); a **retrieval
   contract** ("given a task + token budget, return the most relevant, current, authoritative ≤N
   tokens in priority order"); an **enforced write path** (agents deposit distilled knowledge at
   session end, or the system goes stale); and **deterministic authority resolution**
   (human-verified > recent agent-verified > old anything > deprecated/excluded).

2. **Spec readiness gate & lock.** Specs are behavior-determining artifacts with versions, owners,
   review, and a link from spec version to executed work.

3. **Human-accountability model.** Agents and humans work hand in hand, but **accountability sits
   with humans**. The split is structural, enforced in the data model: an agent MAY *execute*
   (draft/edit spec, submit-for-review, claim, implement, mark AC "met" with evidence, verify a
   context unit); a human MUST *release/assign responsibility* (approve spec → `agent_ready`,
   request-changes, waive AC, force-unlock, supersede/deprecate).

The bet is not any single pillar — it's that the **issue tracker is the place where context
provenance and human accountability meet.**

---

## 2. Per-pillar landscape

### Pillar 1 — Context supply chain
Most crowded *conceptually* ("context engineering" / "context layer for agents" is a recognized
2026 pattern), but fragmented in practice and **decoupled from any unit of work**.

| Player | What they do | What they lack vs. us |
|---|---|---|
| Atlan, DataHub, Neo4j, Redis, Promethium | "Context layer / context management for agents": lineage, freshness, RBAC enforced at the retrieval layer | Data-governance/RAG infra, **not tied to a work-tracking unit**; no enforced write-back; no deterministic authority ranking |

No one in this group has our **enforced consolidation at session end** or the
**human-verified > recent-agent-verified > old > deprecated** ranking contract.

### Pillar 2 — Spec-driven gates
Very active; closest analog to our spec readiness gate / lock — but as an **author-time
methodology for a coding agent**, not a multi-tenant tracker with a human release gate.

| Player | What they do | What they lack vs. us |
|---|---|---|
| GitHub Spec Kit (93k★, Specify→Plan→Tasks→Implement) | Open, model-agnostic spec workflow | Files-on-disk methodology; no human `agent_ready` gate, no accountability model |
| AWS Kiro | EARS notation + SMT solver to catch spec contradictions before codegen | IDE-bound; spec is per-project, not governed across a fleet of work items |
| Tessl (Podjarny/Snyk, $125M) | Spec-as-source + a 10k+ spec registry for correct library use | Targets API hallucination; no work-tracking substrate or human-accountability split |

Martin Fowler's team names the open problem directly: **"governance at scale — specs need versions,
owners, review, and a link from spec version to deployed behavior."** That is exactly the gap our
spec gate + accountability model targets.

### Pillar 3 — Agents claiming/executing issues
Active, but as **dispatch**, not **accountability**.

| Player | What they do | What they lack vs. us |
|---|---|---|
| Linear for Agents | Agents as "app users" — @-mentionable, assignable issues | Assignment ≠ accountability; no execute-vs-release split, no context supply chain |
| GitHub Copilot coding agent | Assign issue → agent opens a PR | Same — dispatch surface only |
| Devin (Cognition), Factory (Droids), Port | Background agents / multi-agent routing / ticket→agent orchestration | Maximize autonomy; no structural "human must release" boundary |

The 2026 data underscores the gap these tools are *not* closing: **~80% of orgs cannot trace an
agent action to a responsible human**, and **Gartner predicts 40% of agentic projects fail** — on
ownership/governance, not model quality.

---

## 3. The seam — our differentiated position

```
        Context-layer vendors            Spec-driven tools            Agent-dispatch trackers
        (Atlan, DataHub, Neo4j)          (Spec Kit, Kiro, Tessl)      (Linear, Copilot, Devin)
                 \                               |                              /
                  \                              |                             /
                   +-----------------------------+----------------------------+
                                                 |
                                          [ THE SEAM ]
                       issue/release as substrate  +  governed context supply chain
                       feeding agents on that work  +  structural human-accountability gate
                                                 |
                                          (currently unoccupied)
```

**No single platform combines all three.** Each incumbent owns one pillar and is converging toward
the center, but the seam — the issue tracker as the place where context provenance *and* human
accountability meet — is currently unoccupied.

**The risk:** Linear and GitHub are best-positioned to grow *into* the seam, because they already
own both the substrate (the tracker) and the dispatch surface. Our defensibility has to come from
depth on the two pillars they don't have today: the **governed context supply chain** (provenance,
freshness, authority ranking, enforced consolidation) and the **structural accountability model**
(execute-vs-release enforced in the data model, not bolted on as a workflow).

---

## 4. Sources

- [Atlan — context layer for AI agents](https://atlan.com/know/context-layer-for-ai-agents/)
- [DataHub — context management](https://datahub.com/blog/context-management/)
- [Neo4j — context engineering tools](https://neo4j.com/blog/agentic-ai/context-engineering-tools/)
- [Jeremy Daly — context engineering for commercial agents](https://www.jeremydaly.com/context-engineering-for-commercial-agent-systems/)
- [Martin Fowler — SDD: Kiro, Spec Kit, Tessl](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)
- [MarkTechPost — best SDD tools 2026](https://www.marktechpost.com/2026/05/08/9-best-ai-tools-for-spec-driven-development-in-2026-kiro-bmad-gsd-and-more-compare/)
- [Linear for Agents](https://linear.app/agents)
- [TECHSY — background coding agents compared](https://techsy.io/en/blog/background-coding-agents-compared)
- [Port — auto-resolve tickets with coding agents](https://docs.port.io/guides/all/automatically-resolve-tickets-with-coding-agents/)
- [HBR — don't treat AI agents like employees](https://hbr.org/2026/05/research-why-you-shouldnt-treat-ai-agents-like-employees)
- [Strata — agent identity governance gap](https://www.strata.io/blog/agentic-identity/the-ai-agent-identity-crisis-new-research-reveals-a-governance-gap/)
- [MarTech/Gartner — 40% of agentic projects will fail](https://martech.org/gartner-40-of-agentic-ai-projects-will-fail-making-humans-indispensable/)
