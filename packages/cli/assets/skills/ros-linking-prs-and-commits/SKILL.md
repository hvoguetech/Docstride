---
name: "ROS · Linking PRs & Commits"
description: "Use after opening a pull request or pushing commits for a claimed issue — link them so traceability, spec-section status, and close gates work."
---

## Link your work back to the issue
Traceability is part of the contract, not optional bookkeeping.

- After opening a PR:
  `link_pull_request(issue_number, pr_number, pr_url, title)`.
- For relevant commits:
  `link_commit(issue_number, commit_sha, message, author)`.
- Tie a spec section to the PR that implements it:
  `update_section_status(section_id, status="implemented", linked_pr_url="<pr url>")`.
- Use the same PR/CI links as **evidence** when marking acceptance criteria `met`.

## Why
Linked PRs/commits feed CI gates, review, and the close gate. Unlinked work looks unfinished to
the platform even if the code is done — so link as you go, not at the end.
