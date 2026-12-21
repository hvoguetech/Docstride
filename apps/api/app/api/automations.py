"""Automation workflow API routes."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.automation import AutomationRule, AutomationExecution
from ..schemas.automation import (
    AutomationRuleCreate,
    AutomationRuleUpdate,
    AutomationRuleResponse,
    AutomationRuleListResponse,
    AutomationExecutionResponse,
    AutomationTestRequest,
    AutomationTestResponse,
)
from ..services.automation_engine import engine
from ..services.event_bus import event_bus

router = APIRouter()


# Register the automation engine as a handler for the event types emitted outside
# of issues.py (issue_*/comment_added/milestone_closed are registered in issues.py). This makes
# rules with these triggers actually fire. Registration is idempotent enough for
# import-time, and EventBus.emit no-ops when no handler is registered.
for _event in (
    "card_moved",
    "card_created",
    "file_uploaded",
    "release_shipped",
    "document_revised",
    "document_review_submitted",
):
    event_bus.on(_event, engine.process_event)


# Available trigger metadata
AVAILABLE_TRIGGERS = [
    {
        "event": "issue_status_changed",
        "name": "Issue Status Changed (in progress / blocked / dev done)",
        "fields": ["issue.title", "issue.number", "old_status", "new_status", "actor.username"],
    },
    {
        "event": "issue_created",
        "name": "Issue Created",
        "fields": ["issue.title", "issue.priority", "issue.state", "actor.username"],
    },
    {
        "event": "issue_closed",
        "name": "Issue Closed",
        "fields": ["issue.title", "issue.number", "actor.username"],
    },
    {
        "event": "issue_state_changed",
        "name": "Issue State Changed",
        "fields": ["issue.title", "old_state", "new_state", "actor.username"],
    },
    {
        "event": "issue_labeled",
        "name": "Label Added",
        "fields": ["issue.title", "label.name", "label.color", "actor.username"],
    },
    {
        "event": "issue_assigned",
        "name": "Issue Assigned",
        "fields": ["issue.title", "assignee.username", "actor.username"],
    },
    {
        "event": "card_moved",
        "name": "Card Moved",
        "fields": ["card.id", "from_column", "to_column", "project.name"],
    },
    {
        "event": "card_created",
        "name": "Card Created",
        "fields": ["card.id", "column.name", "project.name"],
    },
    {
        "event": "file_uploaded",
        "name": "File Uploaded",
        "fields": [
            "file.name",
            "file.mime_type",
            "file.size_bytes",
            "file.folder.name",
            "actor.username",
        ],
    },
    {
        "event": "comment_added",
        "name": "Comment Added",
        "fields": ["comment.body", "issue.title", "issue.number", "actor.username"],
    },
    {
        "event": "release_shipped",
        "name": "Release Shipped",
        "fields": ["release.name", "release.state", "actor.username"],
    },
    {
        "event": "milestone_closed",
        "name": "Milestone Closed",
        "fields": ["milestone.title", "milestone.release.name"],
    },
    {
        "event": "document_revised",
        "name": "Document Revised",
        "fields": [
            "document.title",
            "revision.number",
            "revision.summary",
            "actor.username",
        ],
    },
    {
        "event": "document_review_submitted",
        "name": "Document Review Submitted (batch of comments)",
        "fields": ["document.title", "review.batch_id", "review.count", "actor.username"],
    },
]

# Available action metadata
AVAILABLE_ACTIONS = [
    {
        "type": "change_issue_state",
        "name": "Change Issue State",
        "params": {"state": {"type": "select", "options": ["open", "closed"]}},
    },
    {
        "type": "add_label",
        "name": "Add Label",
        "params": {"label": {"type": "string"}},
    },
    {
        "type": "remove_label",
        "name": "Remove Label",
        "params": {"label": {"type": "string"}},
    },
    {
        "type": "assign_user",
        "name": "Assign User",
        "params": {"username": {"type": "string"}},
    },
    {
        "type": "set_priority",
        "name": "Set Priority",
        "params": {
            "priority": {
                "type": "select",
                "options": ["low", "normal", "high", "critical"],
            }
        },
    },
    {
        "type": "move_card",
        "name": "Move Card",
        "params": {"to_column": {"type": "string"}},
    },
    {
        "type": "create_comment",
        "name": "Create Comment",
        "params": {"body": {"type": "template"}},
    },
    {
        "type": "set_milestone",
        "name": "Set Milestone",
        "params": {"milestone": {"type": "string"}},
    },
    {
        "type": "set_release",
        "name": "Set Release",
        "params": {"release": {"type": "string"}},
    },
    {
        "type": "notify",
        "name": "Send Notification",
        "params": {
            "mention": {"type": "array"},
            "message": {"type": "template"},
        },
    },
    {
        "type": "webhook",
        "name": "Call Webhook",
        "params": {
            "url": {"type": "string"},
            "method": {"type": "select", "options": ["GET", "POST", "PUT"]},
            "body": {"type": "template"},
        },
    },
    {
        "type": "send_release_notes",
        "name": "Send Release Notes",
        "params": {"channel": {"type": "string"}},
    },
]


def get_repository_or_404(
    owner: str, repo: str, db: Session, current_user: User
) -> Repository:
    """Get repository and check permissions."""
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


def get_rule_or_404(
    rule_id: str, repository_id, db: Session
) -> AutomationRule:
    """Get automation rule or raise 404."""
    rule = (
        db.query(AutomationRule)
        .filter(
            AutomationRule.id == rule_id,
            AutomationRule.repository_id == repository_id,
        )
        .first()
    )

    if not rule:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Automation rule not found"
        )

    return rule


# Metadata endpoints (placed before parameterized routes to avoid conflicts)

@router.get("/triggers", response_model=List[dict])
async def list_triggers(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List available automation trigger events with their fields."""
    get_repository_or_404(owner, repo, db, current_user)
    return AVAILABLE_TRIGGERS


@router.get("/actions", response_model=List[dict])
async def list_actions(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List available automation actions with their parameters."""
    get_repository_or_404(owner, repo, db, current_user)
    return AVAILABLE_ACTIONS


# CRUD endpoints

@router.get("", response_model=AutomationRuleListResponse)
async def list_automation_rules(
    owner: str,
    repo: str,
    enabled: Optional[bool] = None,
    trigger_event: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all automation rules in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    query = db.query(AutomationRule).filter(
        AutomationRule.repository_id == repository.id
    )

    if enabled is not None:
        query = query.filter(AutomationRule.enabled == enabled)

    if trigger_event:
        query = query.filter(AutomationRule.trigger_event == trigger_event)

    query = query.order_by(AutomationRule.created_at.desc())

    total = query.count()
    rules = query.offset(skip).limit(limit).all()

    return AutomationRuleListResponse(
        rules=[AutomationRuleResponse.from_orm(rule) for rule in rules],
        total=total,
    )


@router.post("", response_model=AutomationRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_automation_rule(
    owner: str,
    repo: str,
    rule_data: AutomationRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new automation rule."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    rule = AutomationRule(
        repository_id=repository.id,
        name=rule_data.name,
        description=rule_data.description,
        trigger_event=rule_data.trigger_event,
        conditions=[c.model_dump() for c in rule_data.conditions],
        condition_match=rule_data.condition_match,
        actions=[a.model_dump() for a in rule_data.actions],
        created_by_id=current_user.id,
    )

    db.add(rule)
    db.commit()
    db.refresh(rule)

    return AutomationRuleResponse.from_orm(rule)


@router.get("/{rule_id}", response_model=AutomationRuleResponse)
async def get_automation_rule(
    owner: str,
    repo: str,
    rule_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get an automation rule by ID."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)
    return AutomationRuleResponse.from_orm(rule)


@router.patch("/{rule_id}", response_model=AutomationRuleResponse)
async def update_automation_rule(
    owner: str,
    repo: str,
    rule_id: str,
    rule_data: AutomationRuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an automation rule."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)

    update_dict = rule_data.model_dump(exclude_unset=True)

    # Serialize nested models to dicts for JSON columns
    if "conditions" in update_dict and update_dict["conditions"] is not None:
        update_dict["conditions"] = [
            c.model_dump() if hasattr(c, "model_dump") else c
            for c in update_dict["conditions"]
        ]
    if "actions" in update_dict and update_dict["actions"] is not None:
        update_dict["actions"] = [
            a.model_dump() if hasattr(a, "model_dump") else a
            for a in update_dict["actions"]
        ]

    for field, value in update_dict.items():
        setattr(rule, field, value)

    db.commit()
    db.refresh(rule)

    return AutomationRuleResponse.from_orm(rule)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation_rule(
    owner: str,
    repo: str,
    rule_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an automation rule."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)

    db.delete(rule)
    db.commit()


@router.post("/{rule_id}/toggle", response_model=AutomationRuleResponse)
async def toggle_automation_rule(
    owner: str,
    repo: str,
    rule_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle an automation rule enabled/disabled."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)

    rule.enabled = not rule.enabled
    db.commit()
    db.refresh(rule)

    return AutomationRuleResponse.from_orm(rule)


@router.post("/{rule_id}/test", response_model=AutomationTestResponse)
async def test_automation_rule(
    owner: str,
    repo: str,
    rule_id: str,
    test_data: AutomationTestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Dry-run test an automation rule against simulated event data.

    This evaluates conditions but does NOT execute any actions.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)

    # Evaluate conditions only (no action execution)
    matched, condition_details = engine.evaluate_conditions(rule, test_data.event_data)

    # Build list of actions that would execute
    actions_to_execute = []
    if matched:
        for action in (rule.actions or []):
            actions_to_execute.append({
                "type": action.get("type"),
                "params": action.get("params", {}),
            })

    return AutomationTestResponse(
        would_match=matched,
        matched_conditions=condition_details,
        actions_to_execute=actions_to_execute,
    )


@router.get("/{rule_id}/executions", response_model=List[AutomationExecutionResponse])
async def list_executions(
    owner: str,
    repo: str,
    rule_id: str,
    skip: int = 0,
    limit: int = 50,
    success: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List execution history for an automation rule."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rule = get_rule_or_404(rule_id, repository.id, db)

    query = db.query(AutomationExecution).filter(
        AutomationExecution.rule_id == rule.id
    )

    if success is not None:
        query = query.filter(AutomationExecution.success == success)

    executions = (
        query.order_by(AutomationExecution.executed_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    return [AutomationExecutionResponse.from_orm(ex) for ex in executions]
