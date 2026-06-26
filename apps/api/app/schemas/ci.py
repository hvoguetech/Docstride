"""Pydantic schemas for CI/CD quality-gate ingest + reporting (plan §6)."""

from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field, field_validator
import uuid

from ..models.ci import (
    CI_STAGES,
    CI_RUN_SCOPES,
    CI_RUN_STATUSES,
    TEST_RESULT_STATUSES,
)


class CIStageResult(BaseModel):
    """One stage's outcome within a job (plan §6 ``stages[]``)."""
    name: str
    status: str
    evidence_url: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _v_name(cls, v: str) -> str:
        if v not in CI_STAGES:
            raise ValueError(f"invalid stage {v!r}; allowed: {list(CI_STAGES)}")
        return v

    @field_validator("status")
    @classmethod
    def _v_status(cls, v: str) -> str:
        if v not in CI_RUN_STATUSES:
            raise ValueError(f"invalid stage status {v!r}; allowed: {list(CI_RUN_STATUSES)}")
        return v


class CITestReport(BaseModel):
    """One executed test parsed from JUnit (plan §6 ``tests[]``)."""
    file_path: str = Field(..., max_length=500)
    class_name: Optional[str] = Field(None, max_length=255)
    test_name: str = Field(..., max_length=500)
    params: Optional[str] = Field(None, max_length=500)
    status: str
    duration_ms: Optional[int] = None
    retries: int = 0
    failure_type: Optional[str] = Field(None, max_length=255)
    failure_message: Optional[str] = None
    stack_trace: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _v_status(cls, v: str) -> str:
        if v not in TEST_RESULT_STATUSES:
            raise ValueError(f"invalid test status {v!r}; allowed: {list(TEST_RESULT_STATUSES)}")
        return v


class CICoverage(BaseModel):
    """Coverage summary (plan §6 ``coverage``). Accepted for contract parity; the
    COVERAGE *stage* status is what gates in P1 (raw pct is not persisted yet)."""
    lines_pct: Optional[float] = None


class CIACResult(BaseModel):
    """Optional explicit AC verdict from the pipeline (plan §6 ``ac_results[]``).
    Auto-flip wiring lands in P3 (c6g.5); accepted now, applied later."""
    ac_ref: str
    status: str
    evidence_url: Optional[str] = None


class CIRunIngest(BaseModel):
    """Body of ``POST /api/v1/ci/runs`` (plan §6)."""
    scope: str
    repository: str = Field(..., description="owner/repo slug")
    issue_number: Optional[int] = None
    release_name: Optional[str] = None
    commit_sha: Optional[str] = Field(None, max_length=64)
    branch: Optional[str] = Field(None, max_length=255)
    pr_number: Optional[int] = None
    github_run_id: Optional[str] = Field(None, max_length=64)
    github_run_url: Optional[str] = Field(None, max_length=500)
    workflow: Optional[str] = Field(None, max_length=255)
    job: Optional[str] = Field(None, max_length=255)
    external_ref: Optional[str] = Field(None, max_length=255)
    stages: List[CIStageResult] = Field(..., min_length=1)
    tests: List[CITestReport] = []
    coverage: Optional[CICoverage] = None
    ac_results: List[CIACResult] = []

    @field_validator("scope")
    @classmethod
    def _v_scope(cls, v: str) -> str:
        if v not in CI_RUN_SCOPES:
            raise ValueError(f"invalid scope {v!r}; allowed: {list(CI_RUN_SCOPES)}")
        return v


class CIRunIngestResponse(BaseModel):
    """Summary returned from a successful ingest."""
    repository: str
    scope: str
    run_ids: List[uuid.UUID]
    stages_ingested: int
    test_cases_created: int
    test_results_recorded: int
    ac_flipped: List[str] = []
    idempotent_replay: bool


# --- read models (lightweight; richer reporting is c6g.4 / c6g.8) ---

class CIRunResponse(BaseModel):
    id: uuid.UUID
    scope: str
    stage: str
    status: str
    issue_id: Optional[uuid.UUID] = None
    release_id: Optional[uuid.UUID] = None
    commit_sha: Optional[str] = None
    branch: Optional[str] = None
    pr_number: Optional[int] = None
    github_run_id: Optional[str] = None
    github_run_url: Optional[str] = None
    workflow: Optional[str] = None
    job: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CISecretResponse(BaseModel):
    """Returned once when (re)generating the per-repo ingest secret."""
    repository: str
    ci_ingest_secret: str
    note: str = "Store this now; it is shown only once and used to sign POST /api/v1/ci/runs."


# --- flakiness rollup / failure-history reporting (c6g.4, plan §4.4/§8.1) ---

class TestCaseStat(BaseModel):
    """One row of the per-test_case rollup."""
    test_case_id: uuid.UUID
    file_path: str
    class_name: Optional[str] = None
    test_name: str
    params: Optional[str] = None
    identifier: str
    run_count: int
    fail_count: int
    fail_rate: float
    same_commit_flaky: bool
    last_seen_at: Optional[datetime] = None


class TestResultHistoryItem(BaseModel):
    """One run's outcome for a single test_case (failure-history detail)."""
    result_id: uuid.UUID
    ci_run_id: uuid.UUID
    stage: str
    scope: str
    status: str
    commit_sha: Optional[str] = None
    duration_ms: Optional[int] = None
    retries: int
    failure_type: Optional[str] = None
    failure_message: Optional[str] = None
    github_run_url: Optional[str] = None
    created_at: datetime
