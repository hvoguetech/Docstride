"""Built-in spec templates — structured skeletons offered at document creation.

A template is just a title + markdown body whose section headings line up with what the
extraction/scoring pipeline rewards (scope in/out, acceptance criteria, dependencies,
success metrics). Pre-seeding this structure raises the spec-quality score *before* the
readiness gate, so fewer specs bounce. Code-defined for v1; per-workspace/repo custom
templates are a follow-up (would resolve like the prompt registry).
"""

from __future__ import annotations

SPEC_TEMPLATES: list[dict] = [
    {
        "key": "blank",
        "name": "Blank",
        "description": "Start from an empty document.",
        "content": "",
    },
    {
        "key": "feature_spec",
        "name": "Feature Spec / PRD",
        "description": "Full product/feature spec with scope, acceptance criteria, and dependencies.",
        "content": """# {title}

## Problem
_What user/customer problem are we solving, and why now?_

## Goals & Non-Goals
**Goals**
-

**Non-Goals**
-

## Scope
**In scope**
-

**Out of scope**
-

## User Stories
- As a <user>, I want <capability>, so that <benefit>.

## Acceptance Criteria
_Each criterion must be a concrete pass/fail condition (drives the readiness gate)._
- [ ] AC1 —
- [ ] AC2 —

## Dependencies
_External events, services, contracts, or other specs this relies on._
-

## Success Metrics
_Measurable outcomes that tell us this worked._
-

## Risks & Open Questions
-
""",
    },
    {
        "key": "tech_design",
        "name": "Technical Design",
        "description": "Engineering design doc: context, proposed design, alternatives, rollout.",
        "content": """# {title}

## Context
_Background and the problem this design addresses._

## Goals & Non-Goals
-

## Proposed Design
_The approach, key components, and how they fit together._

## Data Model / API
_Schemas, endpoints, contracts, events + payloads._

## Alternatives Considered
-

## Dependencies
-

## Acceptance Criteria
- [ ] AC1 —

## Risks & Rollout
_Migration, backward-compatibility, feature-flagging, and rollback._
-
""",
    },
    {
        "key": "bugfix_spec",
        "name": "Bug Fix Spec",
        "description": "Scoped fix: repro, root cause, fix, and a verifiable test plan.",
        "content": """# {title}

## Problem / Repro
_Steps to reproduce; expected vs actual._

## Root Cause
-

## Proposed Fix
-

## Scope
**In scope**
-

**Out of scope**
-

## Acceptance Criteria
- [ ] Reproduces before, fixed after —
- [ ] Regression test added —

## Test Plan
_How we verify (automated where possible)._
-
""",
    },
]

_BY_KEY = {t["key"]: t for t in SPEC_TEMPLATES}


def list_templates() -> list[dict]:
    return SPEC_TEMPLATES


def get_template(key: str) -> dict | None:
    return _BY_KEY.get(key)
