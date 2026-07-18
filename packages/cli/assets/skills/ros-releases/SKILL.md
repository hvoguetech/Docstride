---
name: "ROS · Releases"
description: "Use to view release scope and progress, create a release (optionally from a spec), and attach issues to a release. Shipping a release is human-only."
---

## Releases group work for planning
A **release** is a planning container that groups issues toward a milestone.

- `list_releases(state="all")` — releases with per-release issue counts and progress.
  `state`: all | planned | in_progress | released | cancelled.
- `create_release(name=..., description=..., target_date=..., spec_document_id=...)` —
  create a release. Pass `spec_document_id` to build it **from a spec**: the name falls back to
  the spec title, the spec's section-linked issues become the release scope, and the spec is
  linked as the release reference. Names are unique per repo (duplicate → 409). `target_date`
  is optional ISO-8601.
- `attach_issue_to_release(issue_number, release)` — add an existing issue to a release by name.

## Accountability
Agents MAY create releases and attach issues. **SHIPPING a release** (marking it `released`) is
**human-only** — don't attempt it; that's the human's release-of-responsibility action (see
`ros-accountability`).
