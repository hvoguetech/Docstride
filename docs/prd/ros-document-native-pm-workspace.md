# ros — Document-Native Agentic Workspace for Product Management

**Type:** Product vision / PRD
**Status:** Draft for discussion

---

## Thesis

The strongest version of this product is **not** "ChatGPT with a document editor." It is a
**document-native agentic workspace**, where a folder of product documents plays the same
role that a code repository plays in Claude Code.

## Core analogy

| Claude Code | Product-management equivalent |
|---|---|
| Code repository | Product workspace |
| Source files | PRDs, research, roadmaps, specs, decision logs |
| `CLAUDE.md` | `PRODUCT.md` or workspace instructions |
| Code search | Requirement and decision search |
| Edit code | Edit specific document sections |
| Run tests | Run document validations |
| Git diff | Requirement diff |
| Compiler errors | Contradictions, omissions and ambiguity |
| Pull request review | Spec review and stakeholder review |
| Subagents | Researcher, PM, designer, analyst, reviewer |
| Slash commands | `/draft-prd`, `/review`, `/update-roadmap` |

Claude Code's reusable skills, persistent project instructions, hooks, permissions and
subagents are particularly relevant patterns to borrow.

## What the product should be

Imagine opening a project folder like:

```text
payments-redesign/
├── PRODUCT.md
├── strategy/
│   ├── vision.md
│   └── goals.md
├── research/
│   ├── interviews/
│   └── competitor-analysis.md
├── requirements/
│   ├── checkout.md
│   ├── refunds.md
│   └── subscriptions.md
├── decisions/
│   └── decision-log.md
├── releases/
│   └── v1.md
└── .product/
    ├── skills/
    ├── agents/
    ├── rules/
    └── templates/
```

The user launches an agent inside this workspace and says:

> Add support for partial refunds. Update all affected requirements, identify unanswered
> questions, and prepare the engineering handoff.

The agent should:

1. Search the workspace.
2. Find affected requirements.
3. Inspect previous decisions and research.
4. Ask only material questions.
5. Propose an implementation plan.
6. Modify the relevant sections — not regenerate every document.
7. Show a structured diff.
8. Run validation checks.
9. Update traceability and decision logs.
10. Prepare outputs for Jira, Linear or engineering.

That is the real "Claude Code for product management."

## The key product primitive: structured document operations

The system should **not** treat a PRD as one large text blob. Each document should
internally contain addressable objects:

```yaml
requirement:
  id: REQ-PAY-014
  title: Partial refund
  status: proposed
  priority: high
  owner: payments-team
  dependencies:
    - REQ-PAY-003
  source:
    - INTERVIEW-018
    - DECISION-007
```

The document can still render as normal Markdown, but the agent understands that this is a
requirement with identity and relationships. This enables commands such as:

```text
/update REQ-PAY-014
/move REQ-PAY-014 to v2
/find-impact REQ-PAY-014
/generate-ac REQ-PAY-014
/show-decisions checkout
```

Without stable identifiers, every edit becomes probabilistic text rewriting.

## The equivalent of "running tests"

This could become the most valuable differentiator. A command such as `/validate-spec`
could check for:

- requirements without acceptance criteria;
- inconsistent terminology;
- conflicting requirements;
- undefined user roles;
- missing error states;
- missing analytics events;
- requirements without research or decision sources;
- dependencies referencing deleted features;
- acceptance criteria that cannot be tested;
- roadmap items without requirements;
- unresolved questions blocking launch.

Example output:

```text
Validation failed: 7 issues

ERROR
REQ-PAY-014 has no behaviour defined for refunds exceeding captured value.

ERROR
REQ-PAY-014 conflicts with DECISION-007.

WARNING
No analytics event exists for partial_refund_completed.

WARNING
The term "account owner" is used in three different ways.
```

This is analogous to a compiler, linter and test suite for product documentation.

## Commands worth building

**Creation**

```text
/draft-prd
/create-feature-spec
/write-user-stories
/generate-acceptance-criteria
/create-research-plan
/create-launch-plan
```

**Analysis**

```text
/review-spec
/find-gaps
/find-contradictions
/check-feasibility
/find-affected-docs
/compare-competitors
/summarise-feedback
```

**Transformation**

```text
/update-requirement
/split-feature
/change-priority
/move-to-release
/rename-concept
/simplify
/convert-to-jira
```

**Synchronisation**

```text
/sync-roadmap
/update-decision-log
/generate-changelog
/sync-linear
/create-engineering-handoff
```

**Stakeholder**

```text
/review-as-engineering
/review-as-design
/review-as-legal
/review-as-sales
/prepare-exec-summary
```

Commands should be reusable workflows, comparable to Claude Code skills: detailed
instructions that load only when required and can be explicitly invoked or selected
automatically.

## Agent roles

You would likely need a small number of specialised agents rather than one enormous PM
prompt.

- **Product manager agent** — owns scope, requirements, prioritisation, open questions and
  document consistency.
- **Research agent** — reads interviews, support tickets, analytics and competitor
  material; separates evidence from assumptions.
- **Engineering reviewer** — finds technical ambiguity, missing edge cases, dependency
  risks and non-testable requirements.
- **Design reviewer** — checks workflows, user states, empty states, accessibility and
  interaction inconsistencies.
- **Data analyst** — defines success metrics, instrumentation, experiment design and
  measurement gaps.
- **Editor** — improves structure and readability without silently changing product
  meaning.

Each agent should receive an isolated task and return findings to an orchestrating PM
agent. Claude Code similarly supports subagents working in separate contexts, rather than
putting every role and every document into one context window.

## The critical interaction model

The product should support four modes.

### 1. Ask

The agent answers questions without changing anything.

> Why did we exclude guest checkout?

It should cite the relevant interview, decision and requirement.

### 2. Plan

The agent proposes what it intends to change.

> Plan how to add team billing.

```text
Files affected:
- requirements/billing.md
- requirements/permissions.md
- releases/v2.md
- decisions/decision-log.md

Open decisions:
- Who can change the payment method?
- Are invoices workspace-level or organisation-level?
```

### 3. Edit

The agent modifies selected objects or sections and shows a diff.

```diff
- Only account owners may request refunds.
+ Account owners and billing administrators may request refunds.
```

### 4. Execute

The agent also performs connected actions: creates Jira tickets; updates Linear; posts a
Slack summary; creates a research survey; updates a roadmap; generates a release note;
sends a review request.

The user should control permissions for each class of action, just as coding agents
distinguish read operations, file changes and external commands. Claude Code uses
permissions and hooks to enforce these boundaries rather than relying only on model
judgment.

## Selective editing is essential

The system should expose operations such as:

```text
replace_section(document, section_id, content)
insert_requirement(after_id, requirement)
rename_entity(old_name, new_name, scope)
move_requirement(requirement_id, destination)
link_evidence(requirement_id, evidence_id)
mark_decision_superseded(decision_id, replacement_id)
```

This provides much more control than asking an LLM to regenerate the full PRD.

Every modification should include: **changed object; reason; supporting evidence;
documents affected; confidence; unresolved questions.**

```text
Changed: REQ-PAY-014
Reason: Customer interviews indicate partial refunds are required.
Evidence: INTERVIEW-018, INTERVIEW-023
Affected: Refund flow, permissions, analytics
Confidence: Medium
Open question: Can support agents initiate partial refunds?
```

## Persistent project intelligence

A project-level `PRODUCT.md` could contain:

```markdown
# Product context

## Product
B2B payments platform for Indian SMBs.

## Primary users
Business owner, accountant, operations manager.

## Product principles
- Prefer recoverable actions.
- Never hide transaction state.
- Require explicit confirmation for money movement.

## Documentation rules
- Every requirement must have acceptance criteria.
- Every P0 requirement must identify failure states.
- Do not call customers "users."
- Values must be represented in INR.
```

The agent should also accumulate corrections:

- The company uses "workspace", not "organisation".
- Roadmap quarters refer to financial-year quarters.
- Acceptance criteria use Given/When/Then.

This parallels Claude Code's distinction between explicitly written project instructions
and automatically accumulated project memory.

## Hooks for product work

Hooks can make deterministic checks run at important moments.

**Before document edit:** ensure the user has edit permission; create a snapshot; detect
locked sections.

**After requirement edit:** rerun traceability; check affected acceptance criteria; update
references.

**Before publishing:** run spec validation; ensure mandatory approvals exist; check for
unresolved P0 questions.

**After approval:** update decision log; notify stakeholders; export implementation
tickets.

This is more reliable than telling the model, "Remember to validate the PRD after every
edit."

## What to build as the MVP

Avoid trying to build the entire product-management operating system initially. Build one
powerful loop:

> Read a product workspace → propose targeted changes → edit selected sections → show
> diffs → validate the resulting specification.

The MVP could have:

- Local or Git-backed Markdown workspace.
- `PRODUCT.md` project instructions.
- Semantic and keyword search.
- Stable section and requirement IDs.
- Ask, plan and edit modes.
- Inline diffs and approval.
- Five commands: `/draft`, `/review`, `/find-gaps`, `/update`, `/validate`.
- A spec linter.
- Git history and rollback.
- Jira or Linear export.

Do **not** begin with Notion integration, ten stakeholder agents, autonomous roadmap
management and dozens of connectors. The differentiated value is **trustworthy
multi-document modification.**

## Best initial user

The best initial user is probably not every product manager. Target product teams that
already maintain substantial written specifications:

- API and infrastructure products;
- fintech and insurance;
- enterprise SaaS;
- regulated workflows;
- complex B2B products;
- teams using spec-driven development;
- product organisations with large Jira or Linear backlogs.

These teams experience the problem most acutely because a change in one requirement often
affects many documents and downstream teams.

## The real moat

The moat would not be the LLM or slash commands. It would be:

1. **Product document graph** — requirements, decisions, evidence, metrics and releases
   linked together.
2. **Reliable edit engine** — precise changes without destroying document structure or
   intent.
3. **Product validation system** — deterministic and model-based checks that improve
   specification quality.
4. **Organisational memory** — why decisions were made, not merely what the latest
   document says.
5. **Workflow integrations** — documents remain synchronised with delivery systems.
6. **Evaluation data** — a growing dataset of good and bad requirements, ambiguity
   patterns, missing edge cases and review outcomes.

## Positioning

> Claude Code understands and modifies a codebase. This product understands and modifies
> the product definition behind the codebase.

Or, more practically:

> An agentic workspace that keeps requirements, decisions, research and delivery plans
> consistent as the product changes.
