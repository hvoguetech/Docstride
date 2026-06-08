"""Automation workflow Pydantic schemas."""

from datetime import datetime
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, Field
import uuid

from ..models.automation import TriggerEvent


class AutomationCondition(BaseModel):
    """Schema for a single automation condition."""
    field: str = Field(..., min_length=1, description="Dot-notation field path, e.g. 'issue.title'")
    op: str = Field(
        default="equals",
        description="Comparison operator",
        pattern="^(equals|not_equals|contains|starts_with|ends_with|in|not_in|greater_than|less_than|is_empty|is_not_empty|matches_regex)$"
    )
    value: Any = Field(default=None, description="Expected value for comparison")


class AutomationAction(BaseModel):
    """Schema for a single automation action."""
    type: str = Field(..., min_length=1, description="Action type, e.g. 'add_label'")
    params: Dict[str, Any] = Field(default_factory=dict, description="Action parameters")


class AutomationRuleCreate(BaseModel):
    """Schema for creating an automation rule."""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    trigger_event: TriggerEvent
    conditions: List[AutomationCondition] = Field(default_factory=list)
    condition_match: str = Field(default="all", pattern="^(all|any)$")
    actions: List[AutomationAction] = Field(..., min_length=1)


class AutomationRuleUpdate(BaseModel):
    """Schema for updating an automation rule."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    enabled: Optional[bool] = None
    trigger_event: Optional[TriggerEvent] = None
    conditions: Optional[List[AutomationCondition]] = None
    condition_match: Optional[str] = Field(None, pattern="^(all|any)$")
    actions: Optional[List[AutomationAction]] = None


class AutomationRuleResponse(BaseModel):
    """Schema for automation rule response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    name: str
    description: Optional[str] = None
    enabled: bool
    trigger_event: TriggerEvent
    conditions: List[Dict[str, Any]] = []
    condition_match: str
    actions: List[Dict[str, Any]] = []
    created_by_id: uuid.UUID
    execution_count: int
    last_executed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class AutomationRuleListResponse(BaseModel):
    """Schema for automation rule list response."""
    rules: List[AutomationRuleResponse]
    total: int


class AutomationExecutionResponse(BaseModel):
    """Schema for automation execution log entry."""
    id: uuid.UUID
    rule_id: uuid.UUID
    trigger_event: str
    event_data: Dict[str, Any]
    conditions_matched: bool
    actions_executed: List[Dict[str, Any]] = []
    success: bool
    error_message: Optional[str] = None
    executed_at: datetime

    class Config:
        from_attributes = True


class AutomationTestRequest(BaseModel):
    """Schema for dry-run testing an automation rule."""
    event_data: Dict[str, Any] = Field(..., description="Simulated event data to test against")


class AutomationTestResponse(BaseModel):
    """Schema for dry-run test result."""
    would_match: bool
    matched_conditions: List[Dict[str, Any]]
    actions_to_execute: List[Dict[str, Any]]
