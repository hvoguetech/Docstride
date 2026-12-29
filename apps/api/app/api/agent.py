"""Agent Context API — single endpoint for full task context, claim issues, update sections."""

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from typing import Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue, issue_assignee_table
from ..models.document import (
    Document,
    DocumentRevision,
    Folder,
    DocumentComment,
    DocumentReview,
    SpecSection,
    AcceptanceCriterion,
    ReviewStatus,
    SPEC_READINESS_TRANSITIONS,
    SPEC_CLAIMABLE_READINESS,
    next_ac_ref,
)
from ..schemas.document import SpecSectionCreate, AcceptanceCriterionCreate
from ..models.linked_pr import LinkedPullRequest
from ..models.gate import TransitionGate
from ..models.reference import issue_document_table
from ..rbac.enforcer import check_permission, get_user_roles
from ..services import issue_graph, activity_log
from ..core.actors import acts_as_agent
from ..core.issue_lock import lock_issue

logger = logging.getLogger(__name__)

VALID_SECTION_STATUSES = ["not_started", "in_progress", "implemented", "reviewed"]


class ClaimIssueRequest(BaseModel):
    agent_name: Optional[str] = None  # optional agent identifier
    # Telemetry / run correlation (nhi.2) — supplied by the agent / capture hook.
    session_id: Optional[str] = None
    model: Optional[str] = None
    git_branch: Optional[str] = None
    git_commit: Optional[str] = None
    cwd: Optional[str] = None


class UpdateSectionStatusRequest(BaseModel):
    status: str = Field(..., description="One of: not_started, in_progress, implemented, reviewed")
    linked_pr_url: Optional[str] = None


class ReportBlockerRequest(BaseModel):
    reason: str = Field(..., description="What is blocking the work (a bad spec bounces back to the PM)")
    release: bool = Field(False, description="Also give up the claim so someone else can pick it up")


async def _emit_status_changed(issue, old_status, new_status, user, repository) -> None:
    """Board-status change event (open → in_progress → blocked / dev_done …) so automations and
    tracker sync see agent progress. Best-effort — never fails the request."""
    if old_status == new_status:
        return
    try:
        from ..services.event_bus import event_bus
        await event_bus.emit("issue_status_changed", {
            "issue": {"id": str(issue.id), "title": issue.title, "number": issue.number,
                      "status": new_status,
                      "priority": str(issue.priority.value) if getattr(issue, "priority", None) is not None else "normal"},
            "old_status": old_status, "new_status": new_status,
            "actor": {"id": str(user.id), "username": user.username,
                      "user_type": getattr(user, "user_type", "human")},
            "repository": {"id": str(repository.id), "name": repository.name},
        })
    except Exception:  # pragma: no cover - events are best-effort
        logger.debug("issue_status_changed emit failed", exc_info=True)

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


@router.get("/context")
async def get_agent_context(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get full context for an agent working on an issue. One API call = everything."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get the issue
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )

    # Get linked documents with their sections
    docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id,
    ).all()

    # Flat list of spec sections across all linked docs — shaped for the UI's
    # AgentContext.spec_sections (id/title/status/agent_assignment/issue_number/pr_url/
    # feedback) and enriched with acceptance_criteria + content + doc info for the agent
    # (a superset; the UI ignores the extra fields).
    spec_sections = []
    for doc in docs:
        sections = db.query(SpecSection).filter(
            SpecSection.document_id == doc.id,
        ).order_by(SpecSection.position).all()
        for sec in sections:
            comments = db.query(DocumentComment).filter(
                DocumentComment.document_id == doc.id,
                DocumentComment.section_ref == sec.title,
                DocumentComment.resolved == False,
                DocumentComment.pending.is_(False),   # unsubmitted review drafts aren't feedback yet
            ).all()
            criteria = db.query(AcceptanceCriterion).filter(
                AcceptanceCriterion.section_id == sec.id,
            ).order_by(AcceptanceCriterion.position).all()
            linked_issue = db.get(Issue, sec.linked_issue_id) if sec.linked_issue_id else None
            spec_sections.append({
                "id": str(sec.id),
                "title": sec.title,
                "status": sec.status,
                "agent_assignment": sec.assigned_agent,
                "issue_number": linked_issue.number if linked_issue is not None else None,
                "pr_url": sec.linked_pr_url,
                "content": sec.content,
                "doc_id": str(doc.id),
                "doc_title": doc.title,
                "doc_is_locked": doc.is_locked,
                "feedback": [{
                    "from": c.author.username if c.author else "unknown",
                    "body": c.body,
                    "resolved": c.resolved,
                } for c in comments],
                "acceptance_criteria": [{
                    "id": str(ac.id),
                    "description": ac.description,
                    "category": ac.category.value if hasattr(ac.category, "value") else str(ac.category),
                    "status": ac.status.value if hasattr(ac.status, "value") else str(ac.status),
                    "evidence": ac.evidence,
                } for ac in criteria],
            })

    # Get linked PRs
    linked_prs = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.issue_id == issue.id,
    ).all()

    # Get related issues (same milestone or same labels)
    related = []
    if issue.milestone_id:
        siblings = db.query(Issue).filter(
            Issue.milestone_id == issue.milestone_id,
            Issue.id != issue.id,
        ).limit(10).all()
        related = [{
            "number": i.number,
            "title": i.title,
            "state": str(i.state.value) if hasattr(i.state, 'value') else str(i.state),
        } for i in siblings]

    # Get transition constraints
    gates = db.query(TransitionGate).filter(
        TransitionGate.repository_id == repository.id,
        TransitionGate.enabled == True,
    ).all()
    constraints = []
    for gate in gates:
        for i, cond in enumerate(gate.conditions or []):
            constraints.append({
                "id": f"{gate.id}:{i}",
                "name": gate.name,
                "type": cond.get("type", ""),
                "description": f"Required for {gate.from_state} \u2192 {gate.to_state}",
                "status": None,
            })

    # Linked work items: the section-issues of this issue's linked spec documents (each
    # SpecSection.linked_issue_id points at its own section-issue). Deduped, excluding the
    # issue itself. Works for issues from either creator (sync-sections / generate-issues).
    beads_info = []
    doc_id_rows = db.execute(
        issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)
    ).fetchall()
    doc_ids = [r.document_id for r in doc_id_rows]
    seen_links: set = set()
    if doc_ids:
        for sec in db.query(SpecSection).filter(
            SpecSection.document_id.in_(doc_ids),
            SpecSection.linked_issue_id.isnot(None),
        ).all():
            if sec.linked_issue_id != issue.id and sec.linked_issue_id not in seen_links:
                seen_links.add(sec.linked_issue_id)
                linked = db.get(Issue, sec.linked_issue_id)
                if linked is not None:
                    beads_info.append({
                        "bead_id": linked.external_ref or str(linked.id),
                        "title": linked.title,
                        "status": linked.status,
                        "type": linked.type,
                    })

    # The linked specs at the version THIS issue was linked to (agent-safety hardening D). If the
    # spec moved on since, say so — the agent must not silently build on a newer spec.
    from ..services import revision_diff
    pins = {r.document_id: r for r in doc_id_rows}
    specs = []
    for doc in docs:
        pin_row = pins.get(doc.id)
        live = revision_diff.live_revision(db, doc)
        pinned = (db.query(DocumentRevision).filter(DocumentRevision.id == pin_row.linked_revision_id).first()
                  if pin_row is not None and pin_row.linked_revision_id else None)
        use = pinned or live
        text = revision_diff.revision_text(use)
        entry = {
            "document_id": str(doc.id), "title": doc.title,
            "is_primary": bool(pin_row.is_primary) if pin_row is not None else False,
            "pinned_revision": pinned.revision_number if pinned else None,
            "live_revision": live.revision_number if live else None,
            "revision_shown": use.revision_number if use else None,
            "content": text[:12000], "content_truncated": len(text) > 12000,
            "spec_drift": None,
        }
        if pinned and live and pinned.id != live.id:
            entry["spec_drift"] = {
                "document_id": str(doc.id), "pinned": pinned.revision_number, "live": live.revision_number,
                "summary_of_changes": revision_diff.section_summary(
                    revision_diff.revision_text(pinned), revision_diff.revision_text(live)),
                "instruction": (f"The spec changed after this issue was linked (v{pinned.revision_number} → "
                                f"v{live.revision_number}). Work from v{pinned.revision_number}; ask a human "
                                f"before building on v{live.revision_number}."),
            }
        specs.append(entry)

    # Budgeted, ranked context window (Phase 1 retrieval contract). The task itself is
    # pinned; the rest of the window is filled with the most relevant, current,
    # authoritative document chunks that fit the token budget.
    from ..services import context_assembly
    context_window = context_assembly.assemble(
        db,
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        query=f"{issue.title}\n{issue.body or ''}",
        budget_tokens=6000,
        pinned=[{"title": f"Task #{issue.number}: {issue.title}", "content": issue.body or issue.title or ""}],
    )

    # The workspace's tech-stack palette (cloud providers/services + capabilities) and the
    # application stacks by category — so the agent/Architect builds WITHIN the decided
    # stack instead of introducing new infra/frameworks (docs/architecture-artifact-plan.md).
    from ..services import tech_stack
    _stack = tech_stack.resolve_for_repository(db, repository)
    tech_stack_ctx = {
        "providers": _stack.get("providers", {}),
        "capabilities": _stack.get("capabilities", {}),
        "stacks": _stack.get("stacks", {}),
        "palette": sorted(tech_stack.palette(_stack)),
    }

    # Cross-session context (atlas #196): surface the signal that would otherwise be lost
    # between sessions — the recurring directions people give agents here, and recent shared
    # findings. Both are best-effort (a failure never fails the context call) and are SEPARATE
    # informational blocks, deliberately NOT merged into context_window/assemble_context — so
    # the "notes never feed retrieval" rule holds (personal notes stay out entirely).
    prior_directions: list = []
    try:
        from ..services import direction_reuse
        _dres = direction_reuse.recurring_directions(
            db, repository.id, subtypes=("steer", "interrupt"), min_occurrences=1, limit=10,
        )
        for d in (_dres.get("directions") or [])[:10]:
            text = d.get("text") or ""
            prior_directions.append({
                "text": text[:280],
                "distinct_runs": d.get("distinct_runs"),
                "occurrences": d.get("occurrences"),
                "last_seen": d.get("last_seen"),
            })
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context prior_directions skipped: %s", e)

    recent_findings: list = []
    try:
        from ..models.note import Note
        _notes = (
            db.query(Note)
            .filter(Note.repository_id == repository.id, Note.is_shared.is_(True))
            .order_by(Note.created_at.desc())
            .limit(10)
            .all()
        )
        for n in _notes:
            body = n.body or ""
            recent_findings.append({
                "id": str(n.id),
                "title": n.title,
                "snippet": (body[:280] + "…") if len(body) > 280 else body,
                "tags": n.tags or [],
                "author_username": n.author.username if n.author else None,
                "issue_number": n.issue_number,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            })
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context recent_findings skipped: %s", e)

    # Session carryover (atlas #198): the most recent per-issue handoffs — "where the last
    # session left off" for THIS issue. Best-effort, issue-scoped, separate informational block.
    carryover: list = []
    try:
        from ..models.issue_carryover import IssueCarryover
        _cos = (
            db.query(IssueCarryover)
            .filter(IssueCarryover.issue_id == issue.id)
            .order_by(IssueCarryover.created_at.desc())
            .limit(3)
            .all()
        )
        for c in _cos:
            summary = c.summary or ""
            carryover.append({
                "id": str(c.id),
                "summary": (summary[:600] + "…") if len(summary) > 600 else summary,
                "next_steps": c.next_steps,
                "author_username": c.author.username if c.author else None,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            })
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context carryover skipped: %s", e)

    # Reflection lessons (atlas #259): human-PROMOTED takeaways for THIS repo/stack — the durable
    # "when using X, do Y first" memory. Advisory like carryover; NOT part of the ranked
    # context_window. Only promoted lessons surface (proposed ones await human review).
    lessons: list = []
    try:
        from ..models.run_lesson import RunLesson
        from ..models.repository import Repository
        from ..services import lesson_memory
        _repo = db.query(Repository).filter(Repository.id == issue.repository_id).first()
        _stack = getattr(_repo, "project_type", None)
        # Prefer lessons most RELEVANT to this task (embedding cosine); fall back to recent when
        # embeddings are unavailable (no key / not yet embedded).
        _query = f"{issue.title}\n{(issue.body or '')[:2000]}"
        _rows = lesson_memory.relevant_lessons(db, issue.repository_id, _query, stack=_stack, limit=8)
        if not _rows:
            _recent = (
                db.query(RunLesson)
                .filter(RunLesson.repository_id == issue.repository_id, RunLesson.status == "promoted")
                .order_by(RunLesson.created_at.desc())
                .limit(20)
                .all()
            )
            _rows = [l for l in _recent
                     if not (l.scope_kind == "stack" and l.scope_value and _stack and l.scope_value != _stack)][:8]
        for l in _rows:
            lessons.append({
                "id": str(l.id), "lesson": l.lesson, "trigger": l.trigger,
                "scope": l.scope_value or l.scope_kind,
            })
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context lessons skipped: %s", e)

    questions_for_you: list = []
    try:
        from ..services import agent_journal as _jq
        questions_for_you = _jq.questions_for_agent(db, issue)
    except Exception as e:  # pragma: no cover - best-effort
        logger.debug("get_agent_context questions skipped: %s", e)

    # Issue files (part I): current versions, and what changed since the agent last listed them
    # (peek — the look position only moves when the agent calls list_issue_files).
    files_ctx: list = []
    files_changed: list = []
    built_from_stale: list = []
    try:
        from ..services import issue_files as _if
        _cur = sorted(_if.current_files(db, issue), key=lambda a: a.filename.lower())
        files_ctx = [_if.file_view(db, a, owner, repo, for_agent=acts_as_agent(current_user)) for a in _cur]
        _fl = _if.list_files(db, issue, current_user, owner, repo, peek=True)
        files_changed = _fl["changed_since_last_look"]
        built_from_stale = _if.stale_snapshots_for(db, issue, current_user)
    except Exception as e:  # pragma: no cover - best-effort
        logger.debug("get_agent_context files skipped: %s", e)

    # The issue's plan (agent work journal; supersedes the atlas #259 working-memory plan) so a fresh
    # session resumes it instead of re-deriving it. Informational, like carryover.
    plan_steps: list = []
    plan_info: Optional[dict] = None
    try:
        from ..services import agent_journal as _journal
        _pv = _journal.plan_view(db, issue)
        if _pv["steps"]:
            plan_steps = [{"position": s["position"], "id": s["id"], "title": s["title"], "text": s["title"],
                           "status": s["status"]} for s in _pv["steps"]]
            plan_info = {"version": _pv["version"], "rollup": _pv["rollup"]}
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context plan skipped: %s", e)

    # Resolved clarifications (atlas #263): human-ANSWERED clarifying questions on the linked
    # spec(s) — authoritative decisions that removed ambiguity the agent would otherwise guess at.
    # Answered-only + capped; a SEPARATE informational block (deliberately NOT merged into the
    # ranked context_window), framed as facts so it informs reasoning without over-prescribing.
    resolved_clarifications: list = []
    try:
        from ..models.document import SpecQuestion
        _doc_ids = [d.id for d in docs]
        if _doc_ids:
            _cq = (
                db.query(SpecQuestion)
                .filter(SpecQuestion.document_id.in_(_doc_ids), SpecQuestion.status == "answered")
                .order_by(SpecQuestion.answered_at.desc())
                .limit(20)
                .all()
            )
            for q in _cq:
                resolved_clarifications.append({
                    "question": q.question,
                    "answer": (q.answer or "")[:600],
                    "source": q.source,
                })
    except Exception as e:  # pragma: no cover - best-effort, never fails the context call
        logger.debug("get_agent_context resolved_clarifications skipped: %s", e)

    return {
        "task": {
            "id": str(issue.id),
            "issue_number": issue.number,
            "number": issue.number,  # kept for back-compat; issue_number is the UI contract
            "title": issue.title,
            "body": issue.body,
            "state": str(issue.state.value) if hasattr(issue.state, 'value') else str(issue.state),
            "priority": str(issue.priority.value) if hasattr(issue.priority, 'value') else str(issue.priority),
            "labels": [l.name for l in issue.labels] if issue.labels else [],
            "assignees": [a.username for a in issue.assignees] if issue.assignees else [],
        },
        # Canonical reference to stamp into commits/PRs so work auto-links to THIS issue,
        # repo-agnostically (docs/issue-linking-plan.md §6). Qualified form is unambiguous
        # from any repo; bare #N works when committing to this project's own repo.
        "commit_reference": f"{owner}/{repo}#{issue.number}",
        "spec_sections": spec_sections,
        # Linked specs at the issue's pinned version, with spec_drift when the spec moved on.
        "linked_specs": specs,
        "spec_drift": [s["spec_drift"] for s in specs if s["spec_drift"]],
        # Human-answered clarifying questions on the linked spec(s) (atlas #263). Authoritative
        # decisions/facts — advisory context, not part of the ranked context_window.
        "resolved_clarifications": resolved_clarifications,
        "beads": beads_info,
        "linked_prs": [{
            "number": pr.github_pr_number,
            "title": pr.title,
            "state": pr.state,
            "url": pr.github_pr_url,
            "branch": pr.branch,
        } for pr in linked_prs],
        "related_issues": related,
        "constraints": constraints,
        "context_window": context_window,
        # Cross-session memory (atlas #196): recurring directions + recent shared findings.
        # Informational reminders, NOT part of the ranked context_window.
        "prior_directions": prior_directions,
        "recent_findings": recent_findings,
        # Per-issue handoff from prior sessions on THIS issue (atlas #198).
        "carryover": carryover,
        # Human-promoted reflection lessons for this repo/stack (atlas #259). Advisory.
        "lessons": lessons,
        # The issue's current working-memory plan (atlas #259). Resume it; keep it updated via PUT plan.
        "plan": plan_steps,
        "plan_info": plan_info,
        # Questions people asked the agent on this issue that still need an answer (agent journal, G).
        "questions_for_you": questions_for_you,
        # Issue files (part I): current versions + what changed since you last listed them, and your
        # outputs built from an older version of an input.
        "files": files_ctx,
        "files_changed": files_changed,
        "built_from_stale": built_from_stale,
        "tech_stack": tech_stack_ctx,
        "agent_instructions": {
            "session_context": "Before starting, skim prior_directions (recurring corrections humans keep giving agents in THIS repo — e.g. 'run tests before handoff', 'use uv not pip') and recent_findings (recent shared notes) so you don't repeat past mistakes or lose known issues. Call get_prior_directions for a deeper/older view.",
            "resolved_clarifications": "resolved_clarifications are human-decided answers to open questions about this spec — treat each Q→A as an authoritative fact and honor it; it removes ambiguity you would otherwise have to guess. They are settled decisions, not tasks or commands.",
            "carryover": "If carryover is present, read it FIRST — it's where the last session on this issue left off (what changed, decisions, and next steps). When you finish, call save_carryover to hand off to the next session.",
            "lessons": "lessons are durable, human-approved takeaways from past runs in this repo/stack ('when using X, do Y first'). Honor them — they encode mistakes already made here.",
            "files": "files are the issue's CURRENT input files (newest version of each; superseded and deprecated versions are left out). Read them with read_issue_file (reads are logged, and each PR / commit / hand-off records which versions you read). files_changed lists new versions and deprecations since you last called list_issue_files — re-read those before continuing. built_from_stale lists your outputs that used an older version.",
            "plan": "plan is the current working task plan (todo|doing|done). Resume it rather than re-deriving; as you work, PUT the updated plan to /issues/<number>/plan so the next session sees progress.",
            "tech_stack": "Build WITHIN the workspace tech_stack above — use its providers/services (palette) and application stacks (frameworks by category). Don't introduce a provider, service, or framework that isn't listed; if the task genuinely needs one, flag it as a gap rather than silently adding it.",
            "planning": "Read the spec sections and their acceptance criteria above. Use `bd create --parent <bead_id> -p <priority>` to decompose into subtasks. Use `bd dep add <child> <parent>` for ordering. Run `bd ready` to find unblocked work.",
            "working": "Run `bd update <id> --claim` to claim a task. Write code, write tests that verify each acceptance criterion. Use `bd close <id> --reason='description'` when done.",
            "commit": f"Reference this issue in EVERY commit message (and PR title/body) so your work auto-links back to it. Use the qualified form `{owner}/{repo}#{issue.number}` (works from any repository), e.g. a trailer line `Refs: {owner}/{repo}#{issue.number}`. A bare `#{issue.number}` also links when you commit to this project's own repo.",
            "acceptance": "For each acceptance criterion: write a test or gather evidence, then call POST /agent/update-ac-status with ac_id, status='met', and evidence (PR URL or test file path). All ACs must be met before closing.",
            "blocked": "If the spec is inadequate, call POST /agent/report-blocker with issue_number and reason. This reverses each in-flight spec to needs_rework, unlocks it for the PM, releases your claim, and records the reason on the spec's review history.",
            "review": "After implementing, call POST /documents/{doc_id}/request-review to get human feedback.",
            "close_gate": "The close endpoint enforces the gate: closing returns 409 if any acceptance criterion is unmet / missing evidence, or the spec went stale since you claimed it. Use GET /agent/check-stale to check staleness ahead of time.",
        },
    }


@router.get("/work-tree")
async def get_work_tree(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get the Beads work tree for an issue — shows agent's decomposed tasks, dependencies, activity."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Postgres work tree: root = this issue; children via 'parent' issue_dependencies
    # edges (decompose writes them); activity from issue_events. Replaces the old Dolt
    # dotted-id hierarchy + Dolt activity log.
    visited: set = set()

    def build_tree(node: Issue, depth: int = 0) -> Optional[dict]:
        if node.id in visited or depth > 6:
            return None
        visited.add(node.id)

        children = []
        for child in issue_graph.get_children(db, node.id):
            child_tree = build_tree(child, depth + 1)
            if child_tree:
                children.append(child_tree)

        activity = activity_log.get_activity(db, issue_id=node.id, limit=10)
        return {
            "id": str(node.id),
            "bead_id": node.external_ref,
            "issue_number": node.number,
            "title": node.title,
            "status": node.state.value if hasattr(node.state, "value") else str(node.state),
            "priority": node.priority.value if hasattr(node.priority, "value") else str(node.priority),
            # First assignee's username (the frontend renders an @assignee chip); the old
            # Dolt node carried a single 'assignee' string. close_reason is omitted — it
            # isn't modeled on Issue and only exists in the (P3) 'closed' event payload.
            "assignee": (node.assignees[0].username if node.assignees else None),
            "created_at": node.created_at.isoformat() if node.created_at else "",
            "closed_at": node.closed_at.isoformat() if node.closed_at else None,
            "external_ref": node.external_ref,
            "dependencies": issue_graph.get_dependencies(db, node.id),
            "children": children,
            "activity": [{
                "event_type": e["event_type"],
                "actor": e["actor"],
                "old_value": e["old_value"],
                "new_value": e["new_value"],
                "comment": e["comment"],
                "created_at": e["created_at"],
            } for e in activity],
        }

    root = build_tree(issue)
    tree = [root] if root else []

    # All activity across the tree, newest-first.
    all_issue_ids: list = []

    def collect_ids(node):
        if node:
            all_issue_ids.append(node["id"])
            for c in node.get("children", []):
                collect_ids(c)

    collect_ids(root)

    all_activity = []
    for iid in all_issue_ids:
        all_activity.extend(activity_log.get_activity(db, issue_id=iid, limit=50))
    all_activity.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    return {
        "issue_number": issue.number,
        "issue_title": issue.title,
        "tree": tree,
        "total_beads": len(all_issue_ids),
        "activity": [{
            "bead_id": e["issue_id"],
            "bead_title": e["issue_title"],
            "event_type": e["event_type"],
            "actor": e["actor"],
            "comment": e["comment"],
            "created_at": e["created_at"],
        } for e in all_activity[:30]],
    }


# ── Spec Transaction Endpoints ──
# All endpoints validate repository access via get_repository_or_404.


def _verify_repo_access(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Verify the user has access to the repository for spec transaction operations."""
    return get_repository_or_404(owner, repo, db, current_user)


# NOTE (final teardown): the Dolt section-lock subsystem endpoints (/snapshot,
# /lock-section, /unlock-section, /pre-close-check, /section-locks, /reconcile,
# /force-unlock-section) were removed — they were vestigial (the live spec lock is
# Document.is_locked in Postgres; these only wrote dead Dolt metadata). Only the
# Postgres staleness check below survives.


@router.get("/check-stale")
async def check_stale(
    owner: str,
    repo: str,
    bead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Check if the spec has changed since the agent took their snapshot.
    Returns stale=true if the spec was modified after the agent started working."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    return spec_tx.check_stale_pg(db, issue)


@router.post("/claim-issue")
async def claim_issue(
    owner: str,
    repo: str,
    issue_number: int,
    data: ClaimIssueRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent claims an issue — assigns itself and sets state to in_progress. Starts round 1 with the first
    phase claimed by the caller; inside a round it takes the hand-off addressed to the caller (rounds)."""
    return await _claim_core(owner, repo, issue_number, data, db, current_user, handoff_only=False)


@router.post("/claim-handoff")
async def claim_handoff(
    owner: str,
    repo: str,
    issue_number: int,
    data: ClaimIssueRequest = ClaimIssueRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Take the pending hand-off addressed to you, or to your agent role, in the issue's open round
    (docs/agent-loop-plan.md, step 2). 409 when nothing is handed to you."""
    return await _claim_core(owner, repo, issue_number, data, db, current_user, handoff_only=True)


async def _claim_core(owner: str, repo: str, issue_number: int, data: ClaimIssueRequest, db: Session,
                      current_user: User, *, handoff_only: bool) -> dict:
    from ..services import rounds as _rounds
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Row-lock the issue for the duration of the claim so concurrent claims SERIALIZE (atlas #347):
    # a second claimant waits until the first commits, then reads the now-held lock below and is
    # rejected — exactly one of two racing claims wins. The wait runs off the event loop
    # (core/issue_lock.py) so it can't stall the worker the first claimant needs to finish.
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    issue = await lock_issue(db, issue)   # one change at a time on this issue

    # Issue lock: cannot claim an issue another user/agent is actively working.
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=423, detail=f"Issue is locked by {holder}")

    # Inside a round, whose turn it is decides who may claim (rounds.on_claim) — routing and the spec
    # gate apply to starting the work.
    _in_round = _rounds.current_round(db, issue) is not None
    if handoff_only and not _in_round:
        raise HTTPException(status_code=409, detail=f"Nothing is handed to you on #{issue.number} — no round is open (claim_issue starts one)")

    # Routed work (agent-readiness M5): a subtask assigned to another agent is reserved for it.
    from ..services import agent_team as _agent_team
    _reserved_for = None if _in_round else _agent_team.reserved_for_other_agent(issue, current_user)
    if _reserved_for:
        raise HTTPException(status_code=409, detail=f"Issue #{issue.number} is assigned to {_reserved_for} — pick other work")

    # Spec readiness gate (F13): if this issue is spec-driven (has linked spec docs),
    # an agent may only claim it once EVERY linked spec is approved (agent_ready, or in_progress
    # because a sibling issue sharing the spec already claimed it) AND locked.
    # Issues with no linked spec are not spec-gated and remain freely claimable.
    linked_docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id
    ).all()
    if linked_docs and not _in_round:
        not_ready = [d for d in linked_docs if (d.readiness or "draft") not in SPEC_CLAIMABLE_READINESS]
        unlocked = [d for d in linked_docs if not d.is_locked]
        if not_ready or unlocked:
            problems = []
            if not_ready:
                problems.append(
                    "not agent_ready: "
                    + ", ".join(f"{d.title} ({d.readiness or 'draft'})" for d in not_ready[:3])
                )
            if unlocked:
                problems.append("not locked: " + ", ".join(d.title for d in unlocked[:3]))
            raise HTTPException(
                status_code=423,
                detail="Spec gate: cannot claim — spec must be approved (agent_ready) and locked. "
                + "; ".join(problems),
            )

    # Rounds: open round 1 / take the hand-off for the caller, or refuse work waiting on someone else.
    _handoff = _rounds.on_claim(db, issue, repository, current_user, handoff_only=handoff_only)

    # Assign the current user (agent) to the issue — whoever implements; agents taking a later phase of a
    # round (build, test …) hold the claim but don't become assignees.
    _first_phase = bool(_handoff.round.phases) and _handoff.phase_key == _handoff.round.phases[0]["key"]
    existing = db.execute(
        issue_assignee_table.select().where(
            issue_assignee_table.c.issue_id == issue.id,
            issue_assignee_table.c.assignee_id == current_user.id,
        )
    ).first()
    if not existing and _first_phase:
        db.execute(issue_assignee_table.insert().values(
            issue_id=issue.id, assignee_id=current_user.id,
        ))

    # Re-claiming a CLOSED issue is a reopen: flip state back to open, clear closed_at,
    # and record a status_changed(closed->open) event (this is what feeds rework's
    # reopen_count).
    if str(issue.state.value if hasattr(issue.state, 'value') else issue.state) == "closed":
        issue.state = "open"
        issue.closed_at = None
        activity_log.record_event(
            db, "status_changed", issue=issue, actor=current_user.username,
            actor_id=current_user.id, old_value="closed", new_value="open",
            comment="Reopened on re-claim",
        )
    # Board status: an agent is now actively working this issue (also flips a 'blocked'
    # issue back into the queue). Guarded to avoid a redundant write on self re-claim.
    claim_old_status = issue.status
    if issue.status != "in_progress":
        from ..services.issue_status import set_status as _set_status
        _set_status(db, issue, "in_progress", actor=current_user, note=f"Picked up by {current_user.username}")

    # Auto-lock the issue to this agent for the duration of the work.
    issue.is_locked = True
    issue.locked_by_id = current_user.id
    issue.locked_at = func.now()
    issue.lock_reason = f"Claimed by {data.agent_name or current_user.username}"

    # If there are linked spec sections, assign the agent name to them
    if data.agent_name:
        sections = db.query(SpecSection).join(
            issue_document_table, SpecSection.document_id == issue_document_table.c.document_id
        ).filter(
            issue_document_table.c.issue_id == issue.id,
            SpecSection.linked_issue_id == issue.id,
        ).all()
        for section in sections:
            section.assigned_agent = data.agent_name
            if section.status == "not_started":
                section.status = "in_progress"

    # Advance readiness lifecycle (transition #5: agent_ready -> in_progress).
    # The spec gate above guarantees every linked doc is agent_ready + locked; move
    # each into in_progress so the readiness state reflects that an agent is working.
    for doc in linked_docs:
        if (doc.readiness or "draft") == "agent_ready" and \
                "in_progress" in SPEC_READINESS_TRANSITIONS.get("agent_ready", set()):
            doc.readiness = "in_progress"

    # Telemetry (nhi.2): open/attach the agent run for this session and bind it to
    # the bead/issue being claimed. Idempotent per session_id; multi-bead sessions
    # accumulate RunBead links. This is what makes agent runs persist to Postgres.
    from ..services import run_lifecycle
    run = run_lifecycle.open_run(
        db,
        session_id=data.session_id,
        agent_user_id=current_user.id,
        agent_name=data.agent_name or current_user.username,
        model=data.model,
        git_branch=data.git_branch,
        git_commit=data.git_commit,
        cwd=data.cwd,
    )
    run_lifecycle.bind_bead(db, run, issue=issue)
    run_id = str(run.id)

    db.commit()
    await _rounds.flush_events(db, repository, current_user)
    await _emit_status_changed(issue, claim_old_status, "in_progress", current_user, repository)

    # Surface the newly-claimed run on the live fleet view (nhi.12). Best-effort.
    from ..services import run_stream
    try:
        run_stream.publish_fleet({
            "type": "run_opened",
            "run_id": run_id,
            "agent_name": data.agent_name or current_user.username,
            "issue_number": issue.number,
        }, repo_id=issue.repository_id)
    except Exception:  # pragma: no cover - streaming is non-critical
        logger.debug("fleet run_opened publish skipped for run %s", run_id)

    return {
        "status": "claimed",
        "issue_number": issue.number,
        "assigned_to": current_user.username,
        "agent_name": data.agent_name,
        "locked": True,
        "locked_by": current_user.username,
        "run_id": run_id,
        "round": _handoff.round.number,
        "phase": _handoff.phase_key,
    }


def reroute_specs_to_rework(db: Session, issue: Issue, reason: str, actor: User) -> list:
    """The real blocker reversal, shared by every blocker entry point so an agent can
    never land on a path that silently skips it.

    Reroutes each in-flight linked spec (in_progress / agent_ready) to needs_rework,
    unlocks the spec content for the PM, releases the issue claim-lock, durably records
    a CHANGES_REQUESTED review (the spec's review history), and emits a
    best-effort bead audit event. Returns the rerouted document ids ([] if there was
    nothing in flight to bounce). Does NOT commit — the caller owns the transaction.
    """
    linked_docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id
    ).all()
    to_reroute = [d for d in linked_docs if (d.readiness or "draft") in ("in_progress", "agent_ready")]
    if not to_reroute:
        return []

    rerouted_ids = []
    for doc in to_reroute:
        current_readiness = doc.readiness or "draft"
        # Validate the move against the readiness state machine before applying.
        if "needs_rework" not in SPEC_READINESS_TRANSITIONS.get(current_readiness, set()):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot transition spec '{doc.title}' from '{current_readiness}' "
                       f"to 'needs_rework'",
            )
        doc.readiness = "needs_rework"
        # Unlock the spec content so the PM can edit again.
        doc.is_locked = False
        doc.locked_by_id = None
        doc.locked_at = None
        doc.lock_reason = None

        # Durably record the blocker reason against this spec as a review.
        db.add(DocumentReview(
            status=ReviewStatus.CHANGES_REQUESTED,
            body=reason,
            reviewer_id=actor.id,
            requested_by_id=actor.id,
            document_id=doc.id,
            issue_id=issue.id,
        ))
        rerouted_ids.append(str(doc.id))

    # Release the issue claim-lock.
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None

    # Audit event on the issue (Postgres issue_events) — the blocker signal rework
    # diagnostics read back.
    activity_log.record_event(
        db, "blocker_reported", issue=issue, actor=actor.username,
        old_value="in_progress", new_value="needs_rework",
        comment=f"Spec rerouted to needs_rework by agent. Reason: {reason}",
    )

    return rerouted_ids


@router.post("/report-blocker")
async def report_blocker(
    owner: str,
    repo: str,
    issue_number: int,
    data: ReportBlockerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent reports it is blocked. Sets the issue's board status to ``blocked`` and records the
    reason. An EXECUTION action, so agent-allowed.

    * If a linked spec is in flight, the blocker is the spec (transition #6: in_progress →
      needs_rework): the spec is unlocked for the PM, rerouted to needs_rework, and the claim is
      released (unchanged behaviour).
    * Otherwise it's a general blocker (waiting on access, a dependency, a decision …): the caller
      keeps the claim unless ``release`` is set. Someone else's claimed issue → 423.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=423, detail=f"Issue #{issue.number} is claimed by {holder}")

    old_status = issue.status
    rerouted_ids = reroute_specs_to_rework(db, issue, data.reason, current_user)
    if not rerouted_ids:
        activity_log.record_event(
            db, "blocker_reported", issue=issue, actor=current_user.username, actor_id=current_user.id,
            old_value=old_status, new_value="blocked", comment=f"Blocked: {data.reason}",
        )
        if data.release and issue.is_locked:
            issue.is_locked = False
            issue.locked_by_id = None
            issue.locked_at = None
            issue.lock_reason = None
    from ..services.issue_status import set_status as _set_status
    _set_status(db, issue, "blocked", actor=current_user, note=f"Blocked: {data.reason}"[:200], record=False)
    if not issue.is_locked:
        from ..services import rounds as _rounds
        _rounds.on_release(db, issue)

    # Pause any run bound to this issue so the reaper doesn't mark it 'stale' while it
    # waits for a human to act on the blocker; it resumes on the next heartbeat. (#221)
    from ..services.run_lifecycle import pause_runs_for_issue
    pause_runs_for_issue(db, issue.id, reason=data.reason)

    db.commit()
    await _emit_status_changed(issue, old_status, "blocked", current_user, repository)

    return {
        "status": "blocked",
        "issue_number": issue.number,
        "specs_rerouted": rerouted_ids,
        "claim_released": bool(rerouted_ids) or bool(data.release),
        "reason": data.reason,
    }


@router.post("/mark-dev-done")
async def mark_dev_done(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent hands off finished code for human review — sets board status to 'dev_done'.

    This is the agent's terminal step: it EXECUTES ("code is done"), it does NOT RELEASE.
    A human still closes the issue after review (that close is where the AC-at-close gate
    fires). Accordingly this action:
      * sets status='dev_done' (a board status, NOT a close) — state stays 'open',
      * does NOT touch Issue.state and does NOT run the close gate,
      * releases the claim-lock so the work leaves the agent's active set and lands in
        the reviewer's input queue,
      * records a status_changed event for the audit trail.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    issue = await lock_issue(db, issue)   # one change at a time on this issue

    # Only the lock holder may hand off (an unlocked issue is fine). Guards against one
    # agent marking another's in-flight work done.
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=423, detail=f"Issue is locked by {holder}")

    # Rounds: dev done = hand the round to its review phase (the accountable person).
    from ..services import rounds as _rounds
    _plan = _rounds.plan_review(db, issue, repository, current_user)
    return await _hand_to_person(repository, issue, db, current_user, _plan)


async def _hand_to_person(repository, issue, db: Session, current_user: User, _plan, *, about=None, note=None) -> dict:
    """The hand-off to a person (review): question gate, "built from" snapshot, board status dev_done, claim
    released, events. Shared by mark_dev_done and hand_off."""
    from ..services import rounds as _rounds

    # Questions people asked the agent must be answered before handing off (agent work journal, G):
    # open / needs-more questions block; answered-but-not-yet-accepted ones only warn.
    from ..services import agent_journal as _journal
    _blocking, _warnings = _journal.question_gate(db, issue)
    if _blocking:
        raise HTTPException(status_code=409, detail={
            "message": (f"{len(_blocking)} question(s) from people still need an answer before hand-off — "
                        "answer them (list_questions / answer_question), then mark dev done"),
            "questions": _blocking})

    # "Built from" snapshot of the hand-off (part I) — taken while the claim still marks its start.
    from ..services import issue_files as _issue_files
    _issue_files.snapshot(db, issue, current_user, kind="dev_done")

    prev_status = issue.status
    _new = _rounds.hand_off(db, issue, repository, current_user, _plan, about=about, note=note)
    from ..services.issue_status import set_status as _set_status
    _set_status(db, issue, "dev_done", actor=current_user, note="Handed off for review", record=False)

    # Release the claim-lock: the work is out of the agent's hands, awaiting human review.
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None

    activity_log.record_event(
        db, "status_changed", issue=issue, actor=current_user.username,
        actor_id=current_user.id, old_value=prev_status, new_value="dev_done",
        comment="Dev done — handed off for human review",
    )

    db.commit()
    await _rounds.flush_events(db, repository, current_user)
    # #346 state-transition integrity: assert on a fresh read — dev_done takes effect or errors,
    # never reports success while the status/lock is unchanged.
    db.refresh(issue)
    if issue.status != "dev_done" or issue.is_locked:
        raise HTTPException(
            status_code=500,
            detail=(f"mark-dev-done did not take effect for issue #{issue.number} "
                    f"(status={issue.status}, is_locked={issue.is_locked})"),
        )
    await _emit_status_changed(issue, prev_status, "dev_done", current_user, repository)

    # Surface the hand-off on the live fleet view. Best-effort.
    from ..services import run_stream
    try:
        run_stream.publish_fleet({
            "type": "dev_done",
            "issue_number": issue.number,
            "agent_name": current_user.username,
        }, repo_id=issue.repository_id)
    except Exception:  # pragma: no cover - streaming is non-critical
        logger.debug("fleet dev_done publish skipped for issue %s", issue.number)

    return {
        "status": issue.status,   # authoritative post-state (re-read)
        "issue_number": issue.number,
        "state": issue.state.value if hasattr(issue.state, "value") else issue.state,
        "locked": bool(issue.is_locked),
        "warnings": [{"type": "question_not_accepted", **w} for w in _warnings],
        "round": _plan.round.number,
        "phase": _new.phase_key,
        "handed_to": _rounds.target_text(db, _new, issue, repository),
    }


class HandOffRequest(BaseModel):
    phase: Optional[str] = Field(None, description="The phase to hand to; default the next one")
    to: Optional[str] = Field(None, description="A username (agent or person); default the phase's owner")
    commit: Optional[str] = Field(None, max_length=80, description="What the next phase works from")
    artifact_id: Optional[str] = Field(None, max_length=80)
    pr: Optional[int] = None
    note: Optional[str] = Field(None, max_length=4000)


@router.post("/hand-off")
async def hand_off(
    owner: str,
    repo: str,
    issue_number: int,
    data: HandOffRequest = HandOffRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Finish your phase of the issue's open round and pass it on (docs/agent-loop-plan.md, step 2): the
    next phase by default, to its owner (an agent role, a named agent or a person). Handing to a person
    is the review hand-off — the same as mark_dev_done (open questions from people block it)."""
    from ..services import rounds as _rounds
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == issue_number).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=423, detail=f"Issue is locked by {holder}")
    plan = _rounds.plan_hand_off(db, issue, repository, current_user, phase=data.phase, to=data.to)
    about = {"commit": data.commit, "artifact_id": data.artifact_id, "pr": data.pr}
    if plan.to_person():
        return await _hand_to_person(repository, issue, db, current_user, plan, about=about, note=data.note)
    new = _rounds.hand_off(db, issue, repository, current_user, plan, about=about, note=data.note)
    old = _rounds.apply_status(issue, new, db, current_user)
    db.commit()
    await _rounds.flush_events(db, repository, current_user)
    if old:
        await _emit_status_changed(issue, old, issue.status, current_user, repository)
    db.refresh(new)
    return {"issue_number": issue.number, "round": plan.round.number, "handed_off": plan.current.phase_key,
            "phase": new.phase_key, "handed_to": _rounds.target_text(db, new, issue, repository),
            "auto": (new.result or {}).get("auto"), "status": issue.status, "locked": bool(issue.is_locked)}


@router.patch("/sections/{section_id}/status")
async def update_section_status(
    owner: str,
    repo: str,
    section_id: str,
    data: UpdateSectionStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update a spec section's status with validation."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    if data.status not in VALID_SECTION_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status '{data.status}'. Must be one of: {VALID_SECTION_STATUSES}",
        )

    section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")

    # Validate status transitions
    valid_transitions = {
        "not_started": ["in_progress"],
        "in_progress": ["implemented", "not_started"],
        "implemented": ["reviewed", "in_progress"],
        "reviewed": ["in_progress"],  # can revert if issues found
    }
    current = section.status
    if current in valid_transitions and data.status not in valid_transitions[current]:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition from '{current}' to '{data.status}'. Valid transitions: {valid_transitions[current]}",
        )

    section.status = data.status
    if data.linked_pr_url:
        section.linked_pr_url = data.linked_pr_url

    # Audit (gpm / MCP): record the section status change in the shared issue_events trail.
    activity_log.record_event(
        db, "section_status_changed", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        old_value=current, new_value=data.status,
        comment=f"Section: {section.title}" + (f" (PR: {data.linked_pr_url})" if data.linked_pr_url else ""),
    )
    db.commit()

    return {
        "id": str(section.id),
        "title": section.title,
        "status": section.status,
        "linked_pr_url": section.linked_pr_url,
    }


# Spec structure is authored by humans; an agent may help draft it ONLY while the spec is
# still PM-editable (readiness draft/needs_rework) and unlocked. Once a human approves it
# (→ agent_ready / in_progress / done) or locks it, the structure is frozen to agents — the
# human owns what becomes agent-ready (accountability-sits-with-humans). Humans are not
# subject to the readiness gate here (they normally author via the /documents endpoints);
# the lock, which freezes structure for everyone, still applies.
_AGENT_EDITABLE_READINESS = {"draft", "needs_rework"}


def _ensure_may_edit_structure(document: Document, current_user: User) -> None:
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=409, detail="Spec is locked; its structure is frozen.")
    if acts_as_agent(current_user):
        readiness = document.readiness.value if hasattr(document.readiness, "value") else str(document.readiness)
        if readiness not in _AGENT_EDITABLE_READINESS:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Agents may add spec structure only while the spec is in "
                    f"{sorted(_AGENT_EDITABLE_READINESS)} (this spec is '{readiness}'). "
                    "Ask a human to add it, or bounce the spec back to draft."
                ),
            )


@router.post("/documents/{doc_id}/sections", status_code=status.HTTP_201_CREATED)
async def create_spec_section(
    owner: str,
    repo: str,
    doc_id: str,
    data: SpecSectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent-facing: draft a section on a spec document (mirrors the human
    ``/documents/{doc_id}/sections``). Allowed for agents only while the spec is
    unapproved and unlocked — see ``_ensure_may_edit_structure``."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    _ensure_may_edit_structure(document, current_user)

    section = SpecSection(
        document_id=doc_id,
        title=data.title,
        content=data.content,
        position=data.position,
        assigned_agent=data.assigned_agent,
    )
    db.add(section)
    db.flush()
    activity_log.record_event(
        db, "section_created", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=data.title, comment=f"Section: {data.title}",
    )
    db.commit()
    db.refresh(section)
    return {
        "id": str(section.id),
        "document_id": str(section.document_id),
        "title": section.title,
        "status": section.status,
        "position": section.position,
    }


@router.post("/sections/{section_id}/acceptance-criteria", status_code=status.HTTP_201_CREATED)
async def create_section_acceptance_criterion(
    owner: str,
    repo: str,
    section_id: str,
    data: AcceptanceCriterionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent-facing: draft an acceptance criterion on a spec section (mirrors the human
    endpoint). Same draft-stage/lock gate as ``create_spec_section``."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    document = db.query(Document).filter(
        Document.id == section.document_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    _ensure_may_edit_structure(document, current_user)

    valid_categories = ("functional", "performance", "security", "ux")
    if data.category not in valid_categories:
        raise HTTPException(status_code=422, detail=f"Invalid category. Must be one of: {valid_categories}")

    ac = AcceptanceCriterion(
        section_id=section_id,
        ref=next_ac_ref(db, section.document_id),
        description=data.description,
        category=data.category,
        position=data.position,
        verification_method=data.verification_method,
    )
    db.add(ac)
    db.flush()
    activity_log.record_event(
        db, "ac_created", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=data.description[:80], comment=f"AC on section: {section.title}",
    )
    db.commit()
    db.refresh(ac)
    return {
        "id": str(ac.id),
        "ref": ac.ref,
        "section_id": str(ac.section_id),
        "description": ac.description,
        "category": ac.category,
        "status": ac.status.value if hasattr(ac.status, "value") else str(ac.status),
    }


@router.delete("/sections/{section_id}/acceptance-criteria/{ac_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_section_acceptance_criterion(
    owner: str,
    repo: str,
    section_id: str,
    ac_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent-facing: delete an acceptance criterion from a spec section (mirrors the human
    endpoint). Same draft-stage/lock gate as create — an agent may remove an AC only while the
    spec is unapproved (readiness draft/needs_rework) and unlocked; waiving an AC on an approved
    spec stays human-only."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    document = db.query(Document).filter(
        Document.id == section.document_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    _ensure_may_edit_structure(document, current_user)

    ac = db.query(AcceptanceCriterion).filter(
        AcceptanceCriterion.id == ac_id,
        AcceptanceCriterion.section_id == section_id,
    ).first()
    if not ac:
        raise HTTPException(status_code=404, detail="Acceptance criterion not found")

    ref = ac.ref
    db.delete(ac)
    db.flush()
    activity_log.record_event(
        db, "ac_deleted", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        old_value=ref, comment=f"AC {ref} on section: {section.title}",
    )
    db.commit()


def _text_to_doc_min(text: str) -> dict:
    """Minimal TipTap/ProseMirror content_json from plain text (one paragraph per line) — the
    fallback when a caller supplies only content_text (the MCP tool normally builds this itself)."""
    lines = text.split("\n") if text else []
    content = [
        {"type": "paragraph", "content": ([{"type": "text", "text": ln}] if ln else [])}
        for ln in lines
    ]
    return {"type": "doc", "content": content or [{"type": "paragraph"}]}


def _text_to_html_min(text: str) -> str:
    import html as _html
    if not text:
        return "<p></p>"
    return "".join(f"<p>{_html.escape(ln)}</p>" for ln in text.split("\n"))


class ReviseSpecBodyRequest(BaseModel):
    content_text: str = Field(..., min_length=1, description="New FULL spec body (markdown/plain text); replaces the whole body")
    content_json: Optional[Any] = None  # TipTap JSON; built from content_text when omitted
    content_html: Optional[str] = None  # built from content_text when omitted
    summary: Optional[str] = Field(None, max_length=500)
    # Stage into the working DRAFT (like a human autosave) instead of going live: the live version, KB
    # and readiness are untouched until the draft is published (POST /documents/{id}/publish).
    draft: bool = False


@router.post("/documents/{doc_id}/revision", status_code=status.HTTP_201_CREATED)
async def revise_spec_body(
    owner: str,
    repo: str,
    doc_id: str,
    data: ReviseSpecBodyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent-facing: replace a spec's BODY with a new revision (mirrors the human
    ``/documents/{doc_id}/revisions``). ``content_text`` REPLACES the whole body — pass the
    complete text, not a diff. Same draft-stage/lock gate as ``create_spec_section``: an agent
    may revise only while the spec is unapproved (readiness draft/needs_rework) and unlocked.
    Creating the revision re-triggers AC/test-spec extraction, scoring, and structure/KB
    re-indexing for human review — exactly like a human edit."""
    from ..core import doc_access
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, doc_access.doc_scope(repository),
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if document.repository_id is None:   # workspace doc: workspace rules decide who may edit
        doc_access.ensure_doc_write(db, repository, document, current_user)

    _ensure_may_edit_structure(document, current_user)

    content_json = data.content_json or _text_to_doc_min(data.content_text)
    content_html = data.content_html or _text_to_html_min(data.content_text)

    # Workspace policy (agent-readiness M2.2): agent edits land as drafts a person publishes.
    from ..services import agent_changes as _agent_changes
    if not data.draft and acts_as_agent(current_user) and _agent_changes.drafts_required(db, document, repository):
        data.draft = True
    if data.draft:
        # Same staging path as a human draft edit (one working draft per doc, overwritten in place).
        from ..schemas.document import DocumentRevisionCreate
        from .documents import create_revision
        rev = await create_revision(owner, repo, doc_id, DocumentRevisionCreate(
            content_text=data.content_text, content_html=content_html, content_json=content_json,
            summary=data.summary, draft=True,
        ), db=db, current_user=current_user)
        return {
            "id": str(rev.id), "document_id": str(document.id),
            "revision_number": rev.revision_number, "title": rev.title, "draft": True,
        }

    # Reuse the human revision's downstream side-effects so an agent edit and a human edit
    # converge (lazy import avoids any import-time cycle between the two API modules).
    from ..services import chunking
    from ..services.event_bus import event_bus
    from .documents import (
        _schedule_spec_extraction, _schedule_spec_scoring,
        _schedule_spec_structure, _schedule_onyx_index,
    )

    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
    ).scalar() or 0
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=max_rev + 1,
        editor_id=current_user.id,
        title=document.title,
        content_json=content_json,
        content_html=content_html,
        content_text=data.content_text,
        summary=data.summary,
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)  # rebuild retrieval chunks for the new content
    activity_log.record_event(
        db, "document_revised", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=f"rev {revision.revision_number}",
        comment=data.summary or f"Spec body revised: {document.title}",
    )
    db.commit()
    db.refresh(revision)

    _schedule_spec_extraction(document.id)  # re-draft AC + test specs for human review
    _schedule_spec_scoring(document.id)     # re-score quality for the new revision
    _schedule_spec_structure(document.id)   # re-check required-structure coverage
    _schedule_onyx_index(document.id)        # re-index new content into the workspace KB
    await event_bus.emit("document_revised", {
        "document": {"id": str(document.id), "title": document.title},
        "revision": {"id": str(revision.id), "number": revision.revision_number,
                     "summary": revision.summary},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })

    return {
        "id": str(revision.id),
        "document_id": str(document.id),
        "revision_number": revision.revision_number,
        "title": revision.title,
        "draft": False,
    }


class SetDocFolderRequest(BaseModel):
    folder_id: Optional[str] = None  # target folder; null/omitted moves the doc to the repo root


@router.post("/documents/{doc_id}/folder")
async def set_document_folder(
    owner: str,
    repo: str,
    doc_id: str,
    data: SetDocFolderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent-facing: move a document into a folder (organizational action). Narrow — only
    changes folder_id, not the doc's content/readiness/etc. (which stay on the human PATCH).
    folder_id null moves it to the repo root. Backs the MCP move_document tool (atlas #251)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.repository_id == repository.id,
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    if data.folder_id:
        folder = db.query(Folder).filter(
            Folder.id == data.folder_id,
            Folder.repository_id == repository.id,
        ).first()
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found in this repository")
        document.folder_id = folder.id
    else:
        document.folder_id = None
    db.commit()
    return {"id": str(document.id), "folder_id": str(document.folder_id) if document.folder_id else None}


class UpdateACStatusRequest(BaseModel):
    ac_id: str = Field(..., description="Acceptance criterion ID (from bead metadata)")
    status: str = Field(..., description="One of: not_met, met, waived")
    evidence: Optional[str] = Field(None, description="PR URL, test log, CI link — required for met/waived")


@router.post("/update-ac-status")
async def update_ac_status_on_bead(
    owner: str,
    repo: str,
    bead_id: str,
    data: UpdateACStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent marks an acceptance criterion as met/not_met on a Dolt bead.
    Evidence is required for 'met'. Only humans can set 'waived'."""
    repository = _verify_repo_access(owner, repo, db, current_user)

    if data.status not in ("not_met", "met", "waived"):
        raise HTTPException(status_code=422, detail="Status must be one of: not_met, met, waived")

    if data.status in ("met", "waived") and not data.evidence:
        raise HTTPException(status_code=422, detail=f"Evidence is required when setting status to '{data.status}'")

    if data.status == "waived" and acts_as_agent(current_user):
        raise HTTPException(status_code=403, detail="Only humans can waive acceptance criteria")

    from ..models.document import AcceptanceCriterion as ACModel
    import uuid as _uuid

    # ── Path 1: Postgres AcceptanceCriterion (UUID primary key). ──
    # ac_id may be a bead-metadata id (not a UUID), in which case this lookup is
    # skipped gracefully instead of raising a DB cast error.
    def _is_uuid(value: str) -> bool:
        try:
            _uuid.UUID(str(value))
            return True
        except (ValueError, AttributeError, TypeError):
            return False

    if _is_uuid(data.ac_id):
        pg_ac = db.query(ACModel).filter(ACModel.id == data.ac_id).first()
        if pg_ac:
            _old_ac = pg_ac.status.value if hasattr(pg_ac.status, "value") else (str(pg_ac.status) if pg_ac.status else None)
            pg_ac.status = data.status
            pg_ac.evidence = data.evidence
            pg_ac.verified_by = current_user.id
            # Audit (gpm / MCP): log the AC status change on the linked issue's trail.
            _ac_issue = issue_graph.resolve_issue(db, repository.id, bead_id)
            activity_log.record_event(
                db, "ac_status_changed", issue=_ac_issue, repository_id=repository.id,
                actor=current_user.username, actor_id=current_user.id,
                old_value=_old_ac, new_value=data.status,
                comment=f"AC {str(data.ac_id)[:8]} → {data.status}" + (f" — {data.evidence}" if data.evidence else ""),
            )
            db.commit()
            # #346 state-transition integrity: assert the status stuck on a fresh read.
            db.refresh(pg_ac)
            _post = pg_ac.status.value if hasattr(pg_ac.status, "value") else str(pg_ac.status)
            if _post != data.status:
                raise HTTPException(
                    status_code=500,
                    detail=f"AC status update did not take effect for {data.ac_id} (status={_post})",
                )

            # Compute all_met across the sibling ACs in the same section.
            siblings = db.query(ACModel).filter(ACModel.section_id == pg_ac.section_id).all()
            all_met = all(
                (s.status.value if hasattr(s.status, "value") else str(s.status)) in ("met", "waived")
                for s in siblings
            )
            return {
                "bead_id": bead_id,
                "ac_id": data.ac_id,
                "status": _post,   # authoritative post-state (re-read)
                "evidence": data.evidence,
                "all_met": all_met,
                "source": "postgres",
            }

    # No Postgres AcceptanceCriterion matched. The Dolt bead-metadata AC fallback was
    # removed in P3 — the Postgres AcceptanceCriterion table is the single authoritative
    # AC store (the AC-at-close gate reads only it).
    raise HTTPException(
        status_code=404,
        detail=f"Acceptance criterion '{data.ac_id}' not found: no Postgres AC with that id. "
               f"(The Dolt bead-metadata AC fallback was removed; ACs live on Postgres "
               f"spec sections.)",
    )


# ── Claim hygiene (agent-safety hardening C) ─────────────────────────────────────


class ReleaseClaimRequest(BaseModel):
    issue_number: int
    reason: Optional[str] = Field(None, description="Why the claim is being given up (logged on the issue)")


@router.post("/release")
async def release_claim(
    owner: str,
    repo: str,
    data: ReleaseClaimRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Give up a claim: frees the issue's claim-lock and puts ``in_progress`` back to ``open`` (a
    ``blocked`` issue stays blocked) so another agent can pick it up. The lock holder may release
    their own claim; releasing someone else's is a workspace owner/admin action done by a person."""
    from ..core.actors import require_human
    from ..models.workspace import Workspace
    repository = _verify_repo_access(owner, repo, db, current_user)
    issue = (db.query(Issue)
             .filter(Issue.repository_id == repository.id, Issue.number == data.issue_number)
             .first())
    if issue is None:
        raise HTTPException(status_code=404, detail=f"Issue #{data.issue_number} not found")
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    if not issue.is_locked:
        return {"issue_number": issue.number, "released": False, "status": issue.status}
    if issue.locked_by_id != current_user.id:
        ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
        roles = get_user_roles(current_user.username, ws.slug) if ws else []
        if not any(r in ("owner", "admin") for r in roles) and repository.owner_id != current_user.id:
            holder = issue.locked_by.username if issue.locked_by else "another user"
            raise HTTPException(status_code=403,
                                detail=f"Issue #{issue.number} is claimed by {holder}; only they or an owner/admin can release it")
        require_human(current_user, "Releasing someone else's claim")
    holder = issue.locked_by.username if issue.locked_by else None
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None
    from ..services import rounds as _rounds
    _rounds.on_release(db, issue)
    if issue.status == "in_progress" and _rounds.current_round(db, issue) is None:
        from ..services.issue_status import set_status as _set_status
        _set_status(db, issue, "open", actor=current_user, note="Claim released", record=False)
    activity_log.record_event(db, "claim_released", issue=issue, actor=current_user.username,
                              actor_id=current_user.id, old_value=holder,
                              comment=(data.reason or "Claim released"))
    db.commit()
    return {"issue_number": issue.number, "released": True, "status": issue.status}


@router.get("/claims")
async def list_my_claims(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The caller's claimed (locked) issues in this repository, with lock age and the state of the
    agent run working on each — so an agent can resume or release its own work."""
    from datetime import datetime, timezone
    from ..models.agent_trace import AgentRun
    repository = _verify_repo_access(owner, repo, db, current_user)
    issues = (db.query(Issue)
              .filter(Issue.repository_id == repository.id, Issue.is_locked.is_(True),
                      Issue.locked_by_id == current_user.id)
              .order_by(Issue.locked_at.asc()).all())
    now = datetime.now(timezone.utc)
    out = []
    for i in issues:
        run = (db.query(AgentRun)
               .filter(AgentRun.issue_id == i.id, AgentRun.agent_user_id == current_user.id)
               .order_by(AgentRun.started_at.desc()).first())
        out.append({
            "issue_number": i.number, "title": i.title, "status": i.status,
            "locked_at": i.locked_at.isoformat() if i.locked_at else None,
            "lock_age_minutes": int((now - i.locked_at).total_seconds() // 60) if i.locked_at else None,
            "run_status": run.status if run else None,
            "run_last_seen": run.last_seen.isoformat() if run and run.last_seen else None,
        })
    return {"claims": out}
