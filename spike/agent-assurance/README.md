# P0 spike — Agent Assurance wedge (cross-vendor control + protected verification)

**Branch:** `spike/agent-assurance-wedge` · **Timebox:** ~2 weeks · **Not for merge to mainline.**
Goal: answer the strategy fork in `docs/strategy/assurance-wedge-decision.md` with a *running demo*,
not a document. Throwaway-quality code is fine; the deliverable is **evidence + a decision**.

## Hypothesis (two binary questions)
1. **Control:** Atlas can govern a **third-party** agent's actions at a chokepoint we own — allow /
   block / require-approval — for at least one real lever, on both **Claude Code** and **Codex**
   (plus the Atlas-native agent as the control case).
2. **Verification:** Atlas can verify the result in an environment the executor **cannot silently
   weaken**, and emit a **proof-of-work card** an authorized human accepts.

If both hold on real third-party agents → the vendor-neutral thesis is real. If control only holds for
Atlas-native → narrow the claim. Log the honest answer either way.

## Use case (bounded + objectively checkable)
**Dependency / vulnerability remediation** on a seeded test repo: a known-vulnerable dependency; the
task is "upgrade it and make the tests pass." Success is objective (scanner clear + protected tests
green + PR opened), which is exactly why it's the right first probe.

## Chokepoints we actually own (where control is technically possible)
Reality: we cannot pause someone else's agent mid-thought. We *can* gate at boundaries we control.
The spike must be explicit about which lever it demonstrates:
- **Tool/data access broker (strongest):** the agent reaches tools/data through Atlas's MCP /
  connector layer (we already lock per-project MCP + curate a connector allowlist). Atlas allows/blocks
  each tool call against policy. → prove: a disallowed tool/connector call is blocked with a reason.
- **Execution sandbox:** the agent runs in the Freestyle VM; Atlas controls credentials, network
  egress, and what's mounted. → prove: the agent cannot reach a resource outside its granted scope.
- **Acceptance gate (weakest, always available):** even a fully external agent's output lands as a PR;
  Atlas gates merge on verification + human approval, and no agent can self-approve. → prove: an
  unverified/self-approved result is refused at the gate.

## Protected verification design
- Verification runs **after** execution, in an environment the executor did not control: a fresh
  isolated Freestyle run with **separate credentials** and a **protected test/AC definition** the
  executor could not edit (tests supplied by Atlas/repo policy, not by the agent's branch).
- Sources of proof, risk-appropriate: protected tests · security scan · a *different* model's review ·
  human approval. Never "the same agent says it's fine."
- Reuse: ACs (requirements), `verify_document` (multi-verifier, human sets `verified_by_human`),
  the human/agent capability ceiling (agents can't approve/verify their own work).

## Proof-of-work card (the common evidence model)
One record per governed task, rendered to GitHub/Slack + Atlas console:
```
request · requirements (met/total) · executing agent + model · authorized scope ·
context/sources · actions/tool-calls · changed artefacts (+ hashes) · verification (tests/scan/reviewer) ·
policy exceptions · cost + duration · final human/verifier approval
```
Most fields already exist (decisions, ACs, audit, LiteLLM cost). The spike assembles them into ONE
schema + a card view.

## Deliverables
- A demo: request → governed run (per chokepoint) → protected verify → proof-of-work card → human accept,
  on **Claude Code, Codex, and Atlas-native**.
- A one-page findings note appended here: which chokepoints held per agent, verification integrity,
  gaps, and the **go/no-go call**.

## Explicitly out of scope for the spike
Multi-use-case coverage, polished UI, full adapter SDK, non-software agents, billing. Prove the two
questions on one use case; everything else follows the decision.
