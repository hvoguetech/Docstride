# Atlas — Wedge Decision Memo

**Date:** 2026-08-11 · **Status:** Decided (evidence-gated) · **Owner:** Marut

## Decision
Atlas leads as an **AI Agent Assurance Layer for software delivery**.

> **Use any software agent. Atlas proves the work.**

Atlas sits *alongside* the customer's existing tools (GitHub/GitLab, Jira/Linear, Slack/Teams, CI,
security scanners), governs what an agent may do, verifies what it claims to have done, and returns a
**proof-of-work card** with evidence, cost, policy status, and approval history. Executors can be
Atlas-native **or third-party** (Claude Code, Codex, Copilot, Linear Agent).

## Buyer
- **Economic buyer / sponsor:** CTO / VP Engineering.
- **Champion:** Head of Platform Engineering / Developer Productivity.
- **Co-signer:** CISO / security.
- **Users:** engineering managers + developers. **PMs** use the spec/AC authoring front door — they
  are *users*, not the buyer.
- **NOT the CEO.** A board/portfolio governance view is a *later report over the same evidence
  ledger*, an up-market expansion — never the initial design target.

## The moat (what we actually own)
The **accountability engine**, not the tracker/docs/coding-agent/chat surfaces:
identity + scoped authority · separation of duties (an agent can't approve/verify its own work) ·
requirement-level evidence (ACs) · protected verification · audit ledger · cost attribution.
Much of this already exists — the participation capability resolver (#567/#568), decisions/governance
capture, `verify_document`, telemetry/audit, LiteLLM spend proxy, ACs, Freestyle sandbox, connector/MCP
policy brokering.

## Non-goals / explicitly parked
These are *not deleted*, but receive **zero net-new strategic investment** until the wedge is proven:
- Replacement tracker / boards / timelines.
- Broad document management, real-time co-edit, folders, Context-Ask — the collaborative-PM breadth.
- A new general-purpose **chat destination**.
- **Internal-tools-for-every-department** app builder — broadest, most crowded (Power Platform, Retool,
  the AI-builders), and it *dilutes the moat* (verification is a nice-to-have for a CRUD app, a must-have
  for prod software). Revisit only as **expansion #2**, and only as *governed agent-built automation*
  (the same moat, wider surface), after the software-delivery engine pulls.
- **Board/CEO governance dashboards** — expansion #1, a report over the ledger, after the wedge pulls.

## The go/no-go — decide with evidence, not a doc
The whole thesis hinges on two capabilities we have **not yet proven**. A time-boxed spike (see
`spike/agent-assurance/README.md`) answers both on ONE bounded, objectively-checkable use case
(**dependency / vulnerability remediation**):

1. **Cross-vendor control at a chokepoint we own** — can Atlas govern a *third-party* agent's actions
   (Claude Code **and** Codex, not just Atlas-native) via the levers we control: MCP/connector
   tool-access brokering, the Freestyle sandbox, and the PR/merge acceptance gate?
2. **Protected verification** — can the result be verified in an environment the executor cannot
   silently weaken (protected tests/ACs, isolated run, separate credentials)?

**Decision rule:**
- **Both hold on real third-party agents →** commit to the vendor-neutral assurance layer (full upside).
- **Control works only for Atlas-native agents →** narrow to "accountable agent platform for software
  delivery"; the collaborative-PM authoring becomes a genuine complement, not a liability.
- Either way we land on a defensible position and stop guessing.

## Keep building now (serves *both* outcomes — the shared spine)
Participation/capability resolver (#567), protected verification, `verify_document`, cost attribution,
**durable execution** (replace the in-memory `run_stream` backbone), and the **proof-of-work card**
(a view over evidence we already capture — highest leverage, cheapest new surface).

## The discipline bar (why this memo exists)
This is the *third* candidate category in a week (collaborative-PM → assurance → internal-tools). The
oscillation is the real risk. **Any future category must clear this bar before it gets engineering
time:** (a) a single, nameable buyer; (b) our accountability moat is a *must-have* there, not a
nice-to-have; (c) it's additive (no migration to prove value); (d) it doesn't re-broaden the product.
"Internal tools for every department" fails (b) and (d). The assurance wedge passes all four.
