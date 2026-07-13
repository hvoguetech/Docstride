"""Unified Spec Advisor schemas — one actionable Finding model over the advisory spec
analyses (quality scoring + structure checks today; tech-readiness later). See spec 185f534d.

Advisory only: nothing here gates a readiness transition. The endpoint normalizes the
existing per-analysis rows into Findings at read time (no new analysis, no migration)."""
from typing import Optional, Dict, Any, List
import uuid

from pydantic import BaseModel


class FindingAction(BaseModel):
    """The concrete next step for a finding. ``action_type`` drives an inline UI control."""
    text: str = ""
    # edit_section | add_ac | link_doc | link_code | waive | none
    action_type: str = "none"


class Finding(BaseModel):
    dimension: str                      # quality | structure | tech_readiness
    check_key: str                      # stable id, e.g. quality.testability
    title: str
    status: str                         # ok | weak | gap
    severity: str                       # info | minor | major
    evidence: Optional[str] = None      # cited span or reference/code pointer
    detail: Optional[Dict[str, Any]] = None  # dimension-specific extras (e.g. the 0-100 score)
    action: FindingAction


class AdvisorSummary(BaseModel):
    overall_status: str                 # ok | weak | gap (worst present)
    total: int
    by_dimension: Dict[str, Dict[str, int]]  # dimension -> {ok, weak, gap}


class SpecAdvisorReport(BaseModel):
    document_id: uuid.UUID
    findings: List[Finding]
    summary: AdvisorSummary
