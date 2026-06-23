"""Beads integration API — direct Dolt database connection, no duplication."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
import secrets

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.document import SpecSection, AcceptanceCriterion
from ..models.issue import Issue, IssueState, IssuePriority, Milestone
from ..models.project import Project, ProjectColumn, ProjectCard, ProjectState
from ..models.repository import Repository
from ..services.beads import beads_service, dolt_execute
from ..services import issue_graph, activity_log

router = APIRouter()


def _get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = db.query(Repository) \
        .join(User, Repository.owner_id == User.id) \
        .filter(User.username == owner, Repository.name == repo) \
        .first()
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


# Bead -> Postgres issue field mappings (one-way mirror)
_BEAD_WORK_TYPES = {"task", "bug", "feature", "epic", "chore"}
# Bead priority: 0=urgent,1=high,2=normal,3=low,4=backlog
_BEAD_PRIORITY_MAP = {0: "critical", 1: "high", 2: "normal", 3: "low", 4: "low"}
_PRIORITY_NAME_TO_ENUM = {
    "critical": IssuePriority.CRITICAL,
    "urgent": IssuePriority.CRITICAL,  # bead priority 0
    "high": IssuePriority.HIGH,
    "normal": IssuePriority.NORMAL,
    "low": IssuePriority.LOW,
    "backlog": IssuePriority.LOW,  # bead priority 4
}


def _int_priority_to_enum(value, default: IssuePriority) -> IssuePriority:
    """Map a bead priority to an IssuePriority enum, falling back to ``default`` when
    missing/unrecognised. Accepts the int form (0=urgent..4=backlog, incl. int-as-string
    like ``"2"``) and the name form (``"high"``/``"HIGH"``) so a loosely-typed subtask
    dict can't silently downgrade an intended priority."""
    if value is None:
        return default
    try:
        name = _BEAD_PRIORITY_MAP.get(int(value))
        if name:
            return _PRIORITY_NAME_TO_ENUM.get(name, default)
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return _PRIORITY_NAME_TO_ENUM.get(value.strip().lower(), default)
    return default

# The only statuses a bead may be moved to via the API. Validating against this set
# (a) rejects typos/garbage and (b) makes the close door reachable by EXACTLY one
# value ('closed'), so the AC-at-close gate cannot be sidestepped with a novel
# free-text status. Kept in sync with the BeadStatusUpdate docstring.
_BEAD_STATUSES = {"open", "in_progress", "closed", "blocked"}
# Statuses that mean "this work is finished" — the back door the F16 gate guards.
_BEAD_CLOSE_STATUSES = {"closed", "done"}


def _gate_and_close_bead(
    db: Session, repository: Repository, bead_id: str, actor: str, reason: str = ""
) -> dict:
    """Shared, gated close path for a bead — the SINGLE back door for closing
    spec-linked work in the Dolt store.

    F16 invariant: if this bead mirrors a Postgres Issue linked to a spec with
    acceptance criteria, the same AC-at-close gate that guards the REST close path
    runs here. A spec-linked bead cannot be closed in Dolt until every acceptance
    criterion is met-with-evidence (or waived). Non-spec beads (no Postgres mirror,
    or no linked spec) stay freely closeable.

    Both POST /beads/{id}/close and PATCH /beads/{id} (status=closed) funnel through
    here so neither door can close work the other would refuse. Raises HTTPException
    409 (before any Dolt write) when blocked; commits the Postgres readiness advance
    and section sync on success.
    """
    from ..services.beads import dolt_execute
    from ..services.gate_checker import gate_checker

    # Resolve the Postgres Issue mirror for this bead (Issue.external_ref == bead id).
    pg_issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.external_ref == bead_id,
    ).first()

    # AC-at-close gate — only meaningful when a spec-linked Issue exists. Reuse the
    # shared checker so REST and bead close paths enforce identical invariants. If
    # blocked, return 409 with the unmet criteria and do NOT touch Dolt.
    if pg_issue is not None:
        result = gate_checker.check_transition(pg_issue, "closed", db)
        if not result["allowed"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Cannot close bead: linked spec acceptance criteria not satisfied",
                    "bead_id": bead_id,
                    "blockers": result["blockers"],
                },
            )

    # Staleness gate (now ENFORCED, not advisory): a bead cannot close if its spec
    # changed under the agent since they snapshotted it. check_stale fail-opens (no
    # snapshot / Dolt unavailable -> not stale), and we additionally swallow any infra
    # error, so this blocks ONLY when staleness is positively confirmed.
    from ..services.spec_transactions import spec_tx
    try:
        stale = spec_tx.check_stale(bead_id)
    except Exception:
        stale = {"stale": False}
    if stale.get("stale"):
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Cannot close bead: the spec changed since you started — re-read and reconcile",
                "bead_id": bead_id,
                "reason": "spec_stale",
                "changes": stale.get("changes", []),
            },
        )

    # Close in Dolt
    success = dolt_execute(
        "UPDATE issues SET status = 'closed', close_reason = :reason, closed_at = NOW() WHERE id = :id",
        {"reason": reason, "id": bead_id}
    )
    if not success:
        raise HTTPException(500, "Failed to close bead")

    activity_log.record_event(
        db, "closed", issue=pg_issue, bead_ref=bead_id, actor=actor,
        old_value="open", new_value="closed", comment=reason,
    )

    # Successful close: advance the linked spec's readiness lifecycle to 'done'
    # (F16). Mirrors the REST close path so 'done' is reachable from either door.
    if pg_issue is not None:
        gate_checker.advance_specs_to_done(pg_issue, db)
        db.commit()

    # Sync to our spec section if linked
    bead = beads_service.get_bead(bead_id)
    if bead and bead.get("external_ref"):
        section = db.query(SpecSection).filter(
            SpecSection.id == bead["external_ref"]
        ).first()
        if section:
            section.status = "implemented"
            db.commit()

    return {"status": "closed", "bead_id": bead_id, "reason": reason}


def _bead_to_issue_fields(bead: dict) -> dict:
    """Map a bead row to Issue fields (state, priority, title, body)."""
    status = (bead.get("status") or "open").lower()
    state = "closed" if status == "closed" else "open"
    try:
        pr = _BEAD_PRIORITY_MAP.get(int(bead.get("priority")), "normal")
    except (TypeError, ValueError):
        pr = "normal"
    parts = []
    header = f"[bead {bead.get('id')} · type={bead.get('issue_type') or 'task'} · status={status}]"
    parts.append(header)
    if bead.get("description"):
        parts.append(str(bead["description"]))
    if bead.get("design"):
        parts.append("\n## Design\n" + str(bead["design"]))
    if bead.get("acceptance_criteria"):
        parts.append("\n## Acceptance\n" + str(bead["acceptance_criteria"]))
    if bead.get("notes"):
        parts.append("\n## Notes\n" + str(bead["notes"]))
    return {"title": bead.get("title") or "(untitled bead)", "body": "\n\n".join(parts),
            "state": state, "priority": pr}


def _bead_parent_id(bid: str):
    """Beads hierarchy is encoded in dotted ids: nhi.1.1 -> nhi.1 -> nhi -> None."""
    return bid.rsplit(".", 1)[0] if "." in bid else None


def _ancestor_epic_id(bid: str, epic_ids: set):
    """Closest ancestor bead whose type is epic (walking the dotted id up), or None."""
    cur = _bead_parent_id(bid)
    while cur:
        if cur in epic_ids:
            return cur
        cur = _bead_parent_id(cur)
    return None


_BOARD_NAME = "Beads"
_BOARD_COLUMNS = ["To Do", "In Progress", "Blocked", "Done"]


def _bead_column(bead: dict) -> str:
    """Pick the board column from the BEAD status (richer than the issue's open/closed)."""
    status = (bead.get("status") or "open").lower()
    if status == "closed":
        return "Done"
    if status == "in_progress":
        return "In Progress"
    if bead.get("is_blocked") or status == "blocked":
        return "Blocked"
    return "To Do"


def _sync_project_board(db: Session, repository, placements):
    """Maintain one synced repo Project with status columns and one card per issue.
    placements: list of (Issue, column_name). Idempotent — moves a card when status changes."""
    project = db.query(Project).filter(
        Project.repository_id == repository.id, Project.name == _BOARD_NAME,
    ).first()
    if not project:
        project = Project(repository_id=repository.id, name=_BOARD_NAME,
                          description="Auto-synced from beads", state="open")
        db.add(project)
        db.flush()

    cols = {}
    for i, cname in enumerate(_BOARD_COLUMNS):
        c = db.query(ProjectColumn).filter(
            ProjectColumn.project_id == project.id, ProjectColumn.name == cname,
        ).first()
        if not c:
            c = ProjectColumn(project_id=project.id, name=cname, position=i)
            db.add(c)
            db.flush()
        cols[cname] = c

    counts = {c.id: db.query(ProjectCard).filter(ProjectCard.column_id == c.id).count() for c in cols.values()}
    for issue, cname in placements:
        target = cols[cname]
        card = db.query(ProjectCard).join(ProjectColumn, ProjectCard.column_id == ProjectColumn.id).filter(
            ProjectColumn.project_id == project.id, ProjectCard.issue_id == issue.id,
        ).first()
        if card:
            if card.column_id != target.id:
                card.column_id = target.id
                card.position = counts.get(target.id, 0)
                counts[target.id] = counts.get(target.id, 0) + 1
        else:
            db.add(ProjectCard(column_id=target.id, issue_id=issue.id, position=counts.get(target.id, 0)))
            counts[target.id] = counts.get(target.id, 0) + 1
    return project


@router.post("/sync-issues")
async def sync_beads_to_issues(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One-way mirror of beads (Dolt, canonical) into Postgres so they appear in dashboards.
    Mapping: epic bead -> Milestone; every other work bead -> Issue, linked to its ancestor
    epic's milestone. Idempotent by external_ref (bead id). Releases are left for real versions."""
    repository = _get_repository_or_404(owner, repo, db, current_user)

    beads = beads_service.list_all()
    work = [
        b for b in beads
        if (b.get("issue_type") or "task") in _BEAD_WORK_TYPES
        and not b.get("ephemeral")
        and not b.get("event_kind")
        and not b.get("wisp_type")
        and b.get("id")
    ]
    by_id = {b["id"]: b for b in work}
    epic_ids = {bid for bid, b in by_id.items() if b.get("issue_type") == "epic"}

    # Pass 1: epic beads -> Milestones
    ms_created = ms_updated = 0
    epic_milestone = {}  # epic bead id -> Milestone
    for bid in epic_ids:
        f = _bead_to_issue_fields(by_id[bid])
        m = db.query(Milestone).filter(
            Milestone.repository_id == repository.id,
            Milestone.external_ref == bid,
        ).first()
        if m:
            m.title, m.description, m.state = f["title"], f["body"], f["state"]
            ms_updated += 1
        else:
            m = Milestone(
                repository_id=repository.id,
                title=f["title"], description=f["body"], state=f["state"],
                external_ref=bid,
            )
            db.add(m)
            ms_created += 1
        epic_milestone[bid] = m
    db.flush()  # assign milestone ids before linking issues

    # Pass 2: non-epic work beads -> Issues, linked to their ancestor epic's milestone
    max_number = db.query(Issue.number).filter(Issue.repository_id == repository.id) \
        .order_by(Issue.number.desc()).first()
    next_number = (max_number[0] if max_number else 0) + 1

    from ..services.gate_checker import gate_checker

    created = updated = 0
    blocked_closes = []  # spec-linked issues a Dolt close tried to force shut past the gate
    placements = []  # (Issue, column_name) for the Kanban board
    for bid, b in by_id.items():
        if bid in epic_ids:
            continue
        f = _bead_to_issue_fields(b)
        anc = _ancestor_epic_id(bid, epic_ids)
        milestone_id = epic_milestone[anc].id if anc and anc in epic_milestone else None
        existing = db.query(Issue).filter(
            Issue.repository_id == repository.id,
            Issue.external_ref == bid,
        ).first()
        if existing:
            existing.title, existing.body = f["title"], f["body"]
            new_state = f["state"]
            # Spec close gate: a bead closed directly in Dolt (e.g. the `bd close`
            # CLI) must not force a spec-linked Postgres issue closed past the
            # AC-at-close gate. If the mirror would close such an issue with unmet
            # criteria, keep it in its current state and report the conflict instead
            # of silently force-closing.
            cur = existing.state.value if hasattr(existing.state, "value") else str(existing.state)
            if new_state == "closed" and cur != "closed":
                gate = gate_checker.check_transition(existing, "closed", db)
                if not gate["allowed"]:
                    new_state = cur
                    blocked_closes.append({
                        "bead_id": bid, "issue_number": existing.number,
                        "blockers": gate["blockers"],
                    })
                else:
                    gate_checker.advance_specs_to_done(existing, db)
            existing.state, existing.priority = new_state, f["priority"]
            existing.milestone_id = milestone_id
            updated += 1
            issue = existing
        else:
            issue = Issue(
                repository_id=repository.id,
                number=next_number,
                title=f["title"], body=f["body"], state=f["state"], priority=f["priority"],
                author_id=current_user.id, external_ref=bid, milestone_id=milestone_id,
            )
            db.add(issue)
            next_number += 1
            created += 1
        placements.append((issue, _bead_column(b)))

    db.flush()  # assign ids to new issues before placing cards
    project = _sync_project_board(db, repository, placements)
    db.commit()
    return {
        "total_beads": len(beads),
        "milestones": {"created": ms_created, "updated": ms_updated},
        "issues": {"created": created, "updated": updated},
        "board": {"project_id": str(project.id), "cards": len(placements)},
        "blocked_closes": blocked_closes,
    }


class SyncSectionsRequest(BaseModel):
    document_id: str


class BeadStatusUpdate(BaseModel):
    bead_id: str
    status: str  # open, in_progress, closed, blocked
    reason: Optional[str] = None


class GenerateApiKeyResponse(BaseModel):
    api_key: str
    username: str


class CreateBeadRequest(BaseModel):
    title: str
    description: str = ""
    priority: int = 2  # 0=urgent, 1=high, 2=normal, 3=low, 4=backlog
    bead_type: str = "task"  # task, bug, epic, message
    parent_bead_id: Optional[str] = None  # discovered-from / child-of
    external_ref: Optional[str] = None  # link to our spec section or issue
    spec_id: Optional[str] = None


class AddDependencyRequest(BaseModel):
    depends_on: str  # bead ID that must be done first


class NudgeRequest(BaseModel):
    target_bead_id: str
    message: str


# Check if Beads Dolt DB is available
@router.get("/status")
async def beads_status(current_user: User = Depends(get_current_user_or_api_key)):
    """Check if Beads Dolt database is accessible."""
    available = beads_service.is_available()
    return {
        "available": available,
        "message": "Beads Dolt database is connected" if available else "Beads Dolt database not reachable. Ensure dolt sql-server is running or dolt CLI is available.",
    }


# ── Dashboard / UI endpoints (read from Dolt) ──

@router.get("/dashboard")
async def beads_dashboard(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Dashboard stats from Dolt — replaces PostgreSQL queries."""
    from ..services.beads import dolt_query

    repository = _get_repository_or_404(owner, repo, db, current_user)
    all_beads = dolt_query("SELECT id, title, status, issue_type, priority, assignee, due_at, pinned, created_at, closed_at FROM issues ORDER BY created_at DESC")
    # recent_activity now comes from Postgres issue_events (P2); the stats above remain
    # on Dolt until the dashboard re-point in P3.
    events = activity_log.get_activity(db, repository_id=repository.id, limit=20)

    total = len(all_beads)
    open_count = sum(1 for b in all_beads if b.get("status") == "open")
    in_progress = sum(1 for b in all_beads if b.get("status") == "in_progress")
    closed = sum(1 for b in all_beads if b.get("status") == "closed")
    blocked = sum(1 for b in all_beads if b.get("status") == "blocked")
    epics = [b for b in all_beads if b.get("issue_type") == "epic"]
    specs = [b for b in epics if b.get("pinned") or True]  # epics are specs
    releases = [b for b in epics if b.get("due_at")]

    return {
        "stats": {
            "total": total,
            "open": open_count,
            "in_progress": in_progress,
            "closed": closed,
            "blocked": blocked,
            "epics": len(epics),
            "releases": len(releases),
        },
        "recent_activity": [{
            "event_type": e.get("event_type"),
            "actor": e.get("actor"),
            "issue_id": e.get("issue_id"),
            "issue_title": e.get("issue_title", ""),
            "comment": e.get("comment"),
            "created_at": str(e.get("created_at", "")),
        } for e in events],
        "specs": [{
            "id": s.get("id"),
            "title": s.get("title"),
            "status": s.get("status"),
            "priority": s.get("priority"),
            "assignee": s.get("assignee"),
            "locked": bool(s.get("pinned")),
            "created_at": str(s.get("created_at", "")),
        } for s in specs],
        "releases": [{
            "id": r.get("id"),
            "title": r.get("title"),
            "status": r.get("status"),
            "due_at": str(r.get("due_at", "")),
            "closed_at": str(r.get("closed_at", "")) if r.get("closed_at") else None,
        } for r in releases],
    }


@router.get("/specs")
async def list_specs(
    owner: str, repo: str,
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List all spec documents (epic beads) from Dolt."""
    from ..services.beads import dolt_query

    epics = dolt_query("""
        SELECT id, title, description, status, priority, assignee,
               pinned, created_at, updated_at, closed_at,
               JSON_EXTRACT(metadata, '$.locked_by') as locked_by
        FROM issues
        WHERE issue_type = 'epic'
        ORDER BY created_at DESC
    """)

    result = []
    for epic in epics:
        # Count children
        children = dolt_query(
            "SELECT id, status FROM issues WHERE id LIKE :prefix AND id NOT LIKE :deeper",
            {"prefix": epic["id"] + ".%", "deeper": epic["id"] + ".%.%"}
        )
        total = len(children)
        done = sum(1 for c in children if c.get("status") == "closed")

        result.append({
            "id": epic.get("id"),
            "title": epic.get("title"),
            "description": (epic.get("description") or "")[:200],
            "status": epic.get("status"),
            "priority": epic.get("priority"),
            "assignee": epic.get("assignee"),
            "locked": bool(epic.get("pinned")),
            "locked_by": epic.get("locked_by"),
            "sections_total": total,
            "sections_done": done,
            "progress": round(done / total * 100) if total > 0 else 0,
            "created_at": str(epic.get("created_at", "")),
        })

    return {"specs": result, "total": len(result)}


@router.get("/releases")
async def list_releases_from_dolt(
    owner: str, repo: str,
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List releases (epic beads with due dates) from Dolt."""
    from ..services.beads import dolt_query

    releases = dolt_query("""
        SELECT id, title, description, status, priority, due_at, closed_at, created_at
        FROM issues
        WHERE issue_type = 'epic' AND due_at IS NOT NULL
        ORDER BY due_at ASC
    """)

    result = []
    for rel in releases:
        children = dolt_query(
            "SELECT id, status FROM issues WHERE id LIKE :prefix",
            {"prefix": rel["id"] + ".%"}
        )
        total = len(children)
        done = sum(1 for c in children if c.get("status") == "closed")

        result.append({
            "id": rel.get("id"),
            "title": rel.get("title"),
            "description": (rel.get("description") or "")[:200],
            "status": rel.get("status"),
            "due_at": str(rel.get("due_at", "")),
            "closed_at": str(rel.get("closed_at", "")) if rel.get("closed_at") else None,
            "tasks_total": total,
            "tasks_done": done,
            "progress": round(done / total * 100) if total > 0 else 0,
            "created_at": str(rel.get("created_at", "")),
        })

    return {"releases": result, "total": len(result)}


# Sync spec sections to Beads
@router.post("/sync-sections")
async def sync_sections_to_beads(
    owner: str,
    repo: str,
    data: SyncSectionsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create Beads tasks from spec sections. Uses external_ref in Dolt for linking."""
    sections = (
        db.query(SpecSection)
        .filter(SpecSection.document_id == data.document_id)
        .order_by(SpecSection.position)
        .all()
    )

    if not sections:
        return {"synced": 0, "message": "No sections found"}

    results = []
    prev_bead_id = None

    for section in sections:
        section_ref = str(section.id)

        # Load acceptance criteria for this section
        criteria = (
            db.query(AcceptanceCriterion)
            .filter(AcceptanceCriterion.section_id == section.id)
            .order_by(AcceptanceCriterion.position)
            .all()
        )
        ac_payload = [
            {
                "id": str(ac.id),
                "description": ac.description,
                "category": ac.category.value if hasattr(ac.category, "value") else str(ac.category),
                "status": "not_met",
            }
            for ac in criteria
        ]

        # Check if already mapped via external_ref in Dolt
        existing = beads_service.find_by_external_ref(section_ref)
        if existing:
            bead_id = existing.get("id")

            # Update ACs on existing bead (they may have been added after initial sync)
            if ac_payload:
                import json
                dolt_execute(
                    "UPDATE issues SET metadata = JSON_SET(COALESCE(metadata, '{}'), "
                    "'$.acceptance_criteria', CAST(:ac_json AS JSON)) WHERE id = :id",
                    {"ac_json": json.dumps(ac_payload), "id": bead_id},
                )

            results.append(
                {"section": section.title, "bead_id": bead_id, "status": "already_synced", "ac_count": len(ac_payload)}
            )
            prev_bead_id = bead_id
            continue

        # Create bead with external_ref set to our section ID
        bead_result = beads_service.create_bead(
            title=section.title,
            description=section.content[:500] if section.content else "",
            priority=2,
            external_ref=section_ref,
            spec_id=section_ref,
        )

        if bead_result.get("ok"):
            bead_id = bead_result.get("bead_id")

            # Add dependency on previous section (sequential order)
            if prev_bead_id and bead_id:
                beads_service.add_dependency(bead_id, prev_bead_id)

            # Write ACs into bead metadata
            if ac_payload and bead_id:
                import json
                dolt_execute(
                    "UPDATE issues SET metadata = JSON_SET(COALESCE(metadata, '{}'), "
                    "'$.acceptance_criteria', CAST(:ac_json AS JSON)) WHERE id = :id",
                    {"ac_json": json.dumps(ac_payload), "id": bead_id},
                )

            results.append(
                {"section": section.title, "bead_id": bead_id, "status": "created", "ac_count": len(ac_payload)}
            )
            prev_bead_id = bead_id
        else:
            results.append(
                {
                    "section": section.title,
                    "bead_id": None,
                    "status": "failed",
                    "error": bead_result.get("error", "Unknown error"),
                }
            )

    synced_count = len([r for r in results if r["status"] != "failed"])

    # ── Dispatch webhook to notify agents of new work ──
    dispatch_result = None
    if synced_count > 0:
        from ..models.workspace import Workspace
        workspace = db.query(Workspace).first()
        webhook_url = None
        webhook_secret = None
        if workspace:
            webhook_url = getattr(workspace, "agent_webhook_url", None)
            webhook_secret = getattr(workspace, "agent_webhook_secret", None)

        if webhook_url:
            from ..services.agent_dispatch import dispatch_batch
            assignments = [
                {
                    "bead_id": r["bead_id"],
                    "section_title": r["section"],
                    "acceptance_criteria": [
                        ac for ac in (
                            # Re-read ACs for this section from the results
                            []  # filled below
                        )
                    ],
                }
                for r in results
                if r["status"] in ("created", "already_synced") and r.get("bead_id")
            ]

            # Attach ACs to each assignment
            for assignment in assignments:
                bead = beads_service.get_bead(assignment["bead_id"])
                if bead:
                    import json as json_mod
                    meta = bead.get("metadata", {})
                    if isinstance(meta, str):
                        try:
                            meta = json_mod.loads(meta)
                        except (json_mod.JSONDecodeError, ValueError):
                            meta = {}
                    assignment["acceptance_criteria"] = meta.get("acceptance_criteria", [])

            context_base_url = f"/api/repos/{owner}/{repo}"
            repo_obj = db.query(Repository).join(
                User, Repository.owner_id == User.id
            ).filter(User.username == owner, Repository.name == repo).first()
            repo_clone_url = ""
            if repo_obj and repo_obj.github_url:
                repo_clone_url = repo_obj.github_url

            dispatch_result = await dispatch_batch(
                webhook_url=webhook_url,
                beads=assignments,
                context_base_url=context_base_url,
                repo_clone_url=repo_clone_url,
                webhook_secret=webhook_secret,
            )

    response = {"synced": synced_count, "beads": results}
    if dispatch_result:
        response["agent_dispatch"] = dispatch_result
    return response


# Get agent work queue — Postgres ready-queue with real cross-issue blocking.
@router.get("/queue")
async def get_agent_queue(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get the agent's work queue -- open issues with no still-open blocker, ordered
    by priority then age (services/issue_graph.get_ready_issues).

    Postgres is the single source of truth: real cross-issue dependencies decide
    readiness (an issue stays hidden until every issue that blocks it is closed).
    Claimed/locked work is intentionally NOT excluded — claim contention is resolved
    at claim time (HTTP 423), matching prior behaviour.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)

    ready = issue_graph.get_ready_issues(db, repository.id)
    tasks = [
        {
            "id": iss.external_ref or str(iss.id),
            "bead_id": iss.external_ref,
            "issue_id": str(iss.id),
            "issue_number": iss.number,
            "title": iss.title,
            "content": (iss.body or "")[:200],
            "status": iss.state.value if hasattr(iss.state, "value") else str(iss.state),
            "priority": iss.priority.value if hasattr(iss.priority, "value") else str(iss.priority),
            "position": i,
        }
        for i, iss in enumerate(ready)
    ]
    # "source" retained for now in case the frontend branches on it; flip/remove in P5
    # once the UI is confirmed Postgres-only.
    return {"source": "postgres", "tasks": tasks}


# Get activity log from Postgres issue_events.
@router.get("/activity")
async def get_activity_log(
    owner: str,
    repo: str,
    bead_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get agent activity log from Postgres (issue_events). Scoped to the repo, or to a
    single issue when ``bead_id`` resolves to one."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id) if bead_id else None
    if bead_id and issue is not None:
        logs = activity_log.get_activity(db, issue_id=issue.id, limit=limit)
    else:
        logs = activity_log.get_activity(db, repository_id=repository.id, limit=limit)
    return {"source": "postgres", "entries": logs}


# Sync bead status back to our section
@router.post("/sync-status")
async def sync_bead_status(
    owner: str,
    repo: str,
    data: BeadStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update our section status based on Beads status change. Looks up via external_ref in Dolt."""
    # Find the bead in Dolt to get its external_ref (our section ID)
    bead = beads_service.get_bead(data.bead_id)
    if not bead:
        raise HTTPException(404, f"Bead {data.bead_id} not found in Dolt")

    external_ref = bead.get("external_ref")
    if not external_ref:
        raise HTTPException(404, f"Bead {data.bead_id} has no external_ref (not linked to a section)")

    # Map Beads status to our status
    status_map = {
        "open": "not_started",
        "in_progress": "in_progress",
        "closed": "implemented",
        "blocked": "not_started",  # blocked reverts to not_started in our system
    }
    our_status = status_map.get(data.status, data.status)

    # Update the section in our DB
    section = db.query(SpecSection).filter(SpecSection.id == external_ref).first()
    if section:
        section.status = our_status
        db.commit()

    return {"status": "synced", "bead_id": data.bead_id, "our_status": our_status}


# Report blocker
@router.post("/report-blocker")
async def report_blocker(
    owner: str,
    repo: str,
    bead_id: Optional[str] = Query(None),
    section_id: Optional[str] = Query(None),
    issue_number: Optional[int] = Query(None),
    reason: str = Query(default=""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent reports being blocked on a task.

    Legacy endpoint. If the blocker maps to a spec-linked issue, it now performs the
    SAME full rework reversal as /agent/report-blocker (readiness -> needs_rework, spec
    unlock, claim release, durable CHANGES_REQUESTED review that feeds rework diagnostics)
    instead of silently marking the bead blocked. Non-spec or un-reroutable beads fall
    back to the lenient mark-blocked behavior."""
    repository = _get_repository_or_404(owner, repo, db, current_user)

    # Update bead status in Dolt
    if bead_id:
        beads_service.update_bead(bead_id, status="blocked")

    # Resolve the linked Postgres issue from whichever identifier we were given.
    issue = None
    if issue_number is not None:
        issue = db.query(Issue).filter(
            Issue.repository_id == repository.id, Issue.number == issue_number,
        ).first()
    if issue is None and section_id:
        sec = db.query(SpecSection).filter(SpecSection.id == section_id).first()
        if sec and sec.linked_issue_id:
            issue = db.query(Issue).filter(Issue.id == sec.linked_issue_id).first()
    if issue is None and bead_id:
        issue = db.query(Issue).filter(
            Issue.repository_id == repository.id, Issue.external_ref == bead_id,
        ).first()

    # Full rework reversal when this maps to a spec-linked issue in flight.
    rerouted = []
    if issue is not None:
        from .agent import reroute_specs_to_rework
        try:
            rerouted = reroute_specs_to_rework(db, issue, reason, current_user)
        except HTTPException:
            rerouted = []  # illegal transition — fall back to the lenient path below

    # Lenient fallback: reset the section for non-spec / un-reroutable beads.
    if section_id:
        section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
        if section:
            section.status = "not_started"  # Reset to not_started when blocked
            section.assigned_agent = None  # Unassign

    db.commit()

    # Create a notification
    from ..services.notifications import notify_assignment

    await notify_assignment(
        "agent_blocked",
        {
            "agent": {"username": current_user.username},
            "bead_id": bead_id,
            "section_id": section_id,
            "reason": reason,
        },
    )

    return {"status": "blocked", "reason": reason, "specs_rerouted": rerouted}


# Generate API key for agent
@router.post("/api-key")
async def generate_api_key(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Generate an API key for the current user (for agent access)."""
    key = f"gpc_{secrets.token_urlsafe(32)}"
    current_user.api_key = key
    db.commit()
    return {"api_key": key, "username": current_user.username}


# List bead mappings (from Dolt external_ref, not our bead_mappings table)
@router.get("/mappings")
async def list_mappings(
    owner: str,
    repo: str,
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List all bead-to-section mappings (from Dolt external_ref field)."""
    mappings = beads_service.get_mappings()
    return [
        {
            "bead_id": m.get("id"),
            "title": m.get("title"),
            "external_ref": m.get("external_ref"),
            "spec_id": m.get("spec_id"),
            "status": m.get("status"),
        }
        for m in mappings
    ]


# ── Agent-initiated bead operations ──

@router.post("/create")
async def create_bead(
    owner: str,
    repo: str,
    data: CreateBeadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent creates a new bead — for sub-tasks, discovered bugs, decomposed work.
    Uses Beads native --parent for hierarchical IDs (parent.1, parent.2, etc.)."""
    result = beads_service.create_bead(
        title=data.title,
        description=data.description,
        priority=data.priority,
        external_ref=data.external_ref,
        spec_id=data.spec_id,
        parent_id=data.parent_bead_id,
        bead_type=data.bead_type,
    )

    if not result.get("ok"):
        raise HTTPException(500, f"Failed to create bead: {result.get('error', 'unknown')}")

    bead_id = result.get("bead_id")

    # Emit notification
    try:
        from ..services.notifications import notify_assignment
        await notify_assignment("bead_created", {
            "bead": {"id": bead_id, "title": data.title, "type": data.bead_type},
            "parent": data.parent_bead_id,
            "actor": {"username": current_user.username},
        })
    except:
        pass

    return {
        "bead_id": bead_id,
        "title": data.title,
        "type": data.bead_type,
        "priority": data.priority,
        "parent": data.parent_bead_id,
    }


@router.post("/{bead_id}/dependency")
async def add_bead_dependency(
    owner: str,
    repo: str,
    bead_id: str,
    data: AddDependencyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Add a dependency — this issue is blocked by another (Postgres edge).

    ``bead_id`` and ``depends_on`` are resolved to Postgres Issues (by external_ref or
    UUID id) and recorded as an ``issue_dependencies`` row.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    blocker = issue_graph.resolve_issue(db, repository.id, data.depends_on)
    if issue is None:
        raise HTTPException(404, f"Issue {bead_id} not found")
    if blocker is None:
        raise HTTPException(404, f"Dependency target {data.depends_on} not found")
    if issue.id == blocker.id:
        raise HTTPException(400, "An issue cannot depend on itself")
    try:
        issue_graph.add_dependency(db, issue.id, blocker.id, created_by=current_user.id)
    except ValueError as exc:
        # e.g. the edge would create a dependency cycle.
        raise HTTPException(400, str(exc))
    db.commit()
    return {"status": "dependency_added", "bead_id": bead_id, "depends_on": data.depends_on}


@router.get("/{bead_id}")
async def get_bead(
    owner: str,
    repo: str,
    bead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get full details of a bead including dependencies and activity."""
    bead = beads_service.get_bead(bead_id)
    if not bead:
        raise HTTPException(404, f"Bead {bead_id} not found")

    # Dependencies + activity now come from Postgres (issue_dependencies / issue_events).
    # `bead` itself still reads Dolt — re-homed in P3 (bead -> Issue).
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    deps = issue_graph.get_dependencies(db, issue.id) if issue is not None else []
    if issue is not None:
        activity = activity_log.get_activity(db, issue_id=issue.id, limit=20)
    else:
        activity = activity_log.get_activity(db, repository_id=repository.id, limit=20)

    return {
        "bead": bead,
        "dependencies": deps,
        "activity": activity,
    }


@router.patch("/{bead_id}")
async def update_bead(
    owner: str,
    repo: str,
    bead_id: str,
    status: Optional[str] = None,
    assignee: Optional[str] = None,
    priority: Optional[int] = None,
    reason: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update a bead's status, assignee, or priority.

    Back-door enforcement (F16): a status change to a close state ('closed'/'done')
    is the SAME back door as POST /beads/{id}/close, so it runs through the shared
    gated close path — a spec-linked bead cannot be closed here while any acceptance
    criterion is unmet/unevidenced. Constraining ``status`` to the known bead set
    also prevents sneaking work closed under an unvalidated free-text status.
    """
    # Validate status up front so a typo or a novel free-text value can never reach
    # the Dolt write (and so 'closed' is the only door into the close path).
    if status is not None and status not in _BEAD_STATUSES:
        raise HTTPException(
            400,
            f"Invalid status '{status}'. Allowed: {', '.join(sorted(_BEAD_STATUSES))}",
        )

    # Closing via PATCH funnels through the same gated close logic as the close
    # route. This blocks (409) before any Dolt write when ACs are unsatisfied, and
    # also handles closed_at, the 'closed' event, readiness advance, and section
    # sync — so the two close doors are behaviourally identical.
    if status in _BEAD_CLOSE_STATUSES:
        repository = _get_repository_or_404(owner, repo, db, current_user)
        # Raises 409 (before any Dolt write) if the AC-at-close gate blocks.
        _gate_and_close_bead(
            db, repository, bead_id, actor=current_user.username, reason=reason
        )
        # Apply any non-status updates (assignee/priority) alongside the close.
        side_updates = {}
        if assignee:
            side_updates["assignee"] = assignee
        if priority is not None:
            side_updates["priority"] = str(priority)
        if side_updates:
            beads_service.update_bead(bead_id, **side_updates)
            if assignee:
                assignee_issue = issue_graph.resolve_issue(db, repository.id, bead_id)
                activity_log.record_event(
                    db, "assigned", issue=assignee_issue, bead_ref=bead_id,
                    actor=current_user.username, new_value=assignee,
                    comment=f"Assigned to {assignee}",
                )
                db.commit()
        return {
            "status": "updated",
            "bead_id": bead_id,
            "updates": {"status": "closed", **side_updates},
        }

    updates = {}
    if status:
        updates["status"] = status
    if assignee:
        updates["assignee"] = assignee
    if priority is not None:
        updates["priority"] = str(priority)

    if not updates:
        raise HTTPException(400, "No updates provided")

    # Get old values for event logging
    old_bead = beads_service.get_bead(bead_id)
    old_status = old_bead.get("status") if old_bead else None

    success = beads_service.update_bead(bead_id, **updates)
    if not success:
        raise HTTPException(500, "Failed to update bead")

    # NOTE (P3): this non-close branch is unreachable in prod today — beads_service.update_bead
    # writes to the dead Dolt store and 500s above. The status WRITE re-points to the new
    # issues.status column in P3; these emit_event calls move to activity_log.record_event then.
    from ..services.beads import emit_event
    if status:
        emit_event(bead_id, "status_changed", actor=current_user.username,
                   old_value=old_status, new_value=status)
    if assignee:
        emit_event(bead_id, "assigned", actor=current_user.username,
                   new_value=assignee, comment=f"Assigned to {assignee}")

    return {"status": "updated", "bead_id": bead_id, "updates": updates}


@router.post("/{bead_id}/close")
async def close_bead(
    owner: str,
    repo: str,
    bead_id: str,
    reason: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Close a bead with a reason. Also updates linked spec section if exists.

    Back-door enforcement (F16): if this bead mirrors a Postgres Issue that is
    linked to a spec with acceptance criteria, the same AC-at-close gate that
    guards the REST close path runs here too. A spec-linked bead cannot be closed
    via Dolt until every acceptance criterion is met-with-evidence (or waived).
    Non-spec beads (no Postgres mirror, or no linked spec) stay freely closeable.

    Delegates to the shared ``_gate_and_close_bead`` helper so this route and the
    PATCH-status close door are guaranteed to enforce identical invariants.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    return _gate_and_close_bead(
        db, repository, bead_id, actor=current_user.username, reason=reason
    )


class DecomposeRequest(BaseModel):
    subtasks: list[dict]


@router.post("/{bead_id}/decompose")
async def decompose_bead(
    owner: str,
    repo: str,
    bead_id: str,
    data: DecomposeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent decomposes an issue into sub-tasks — Postgres Issue rows + a sequential
    ``issue_dependencies`` chain (each child blocked by the previous one).

    subtasks: [{"title": "...", "description": "...", "priority": 2}, ...]
    Children inherit the parent's milestone so they roll up under the same epic.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    parent = issue_graph.resolve_issue(db, repository.id, bead_id)
    if parent is None:
        raise HTTPException(404, f"Issue {bead_id} not found")

    # Next issue number for this repo (same pattern as the sync mirror).
    max_number = (
        db.query(Issue.number)
        .filter(Issue.repository_id == repository.id)
        .order_by(Issue.number.desc())
        .first()
    )
    next_number = (max_number[0] if max_number else 0) + 1

    created = []
    prev_issue = None
    for i, task in enumerate(data.subtasks):
        child = Issue(
            repository_id=repository.id,
            number=next_number,
            title=task.get("title") or f"Subtask {i + 1}",
            body=task.get("description", ""),
            state=IssueState.OPEN,
            priority=_int_priority_to_enum(task.get("priority"), parent.priority),
            author_id=current_user.id,
            milestone_id=parent.milestone_id,
        )
        db.add(child)
        db.flush()
        next_number += 1
        # Hierarchy: a 'parent' edge records the parent->child relationship the old
        # dotted bead ids used to encode. It's inert for the ready-queue (which only
        # considers 'blocks' edges) but lets a future Postgres work-tree reconstruct it.
        issue_graph.add_dependency(
            db, child.id, parent.id, type="parent", created_by=current_user.id
        )
        # Sequential dependency: each child is blocked by the previous one.
        if prev_issue is not None:
            issue_graph.add_dependency(
                db, child.id, prev_issue.id, created_by=current_user.id
            )
        activity_log.record_event(
            db, "created", issue=child, actor=current_user.username,
            actor_id=current_user.id,
            comment=f"Decomposed from {parent.external_ref or parent.number}",
        )
        created.append(
            {"issue_id": str(child.id), "issue_number": child.number, "title": child.title}
        )
        prev_issue = child

    db.commit()
    return {
        "parent_bead_id": bead_id,
        "parent_issue_id": str(parent.id),
        "subtasks_created": len(created),
        "subtasks": created,
        "errors": [],
    }
