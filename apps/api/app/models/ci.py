"""CI/CD quality-gate models — pipeline runs and test-case-granular results.

A :class:`CIRun` is one pipeline stage of one GitHub Actions job, scoped to
either an *issue* (its PR gates the issue close / merge) or a *release* (the
aggregate run gates ``Release.state -> RELEASED``). One job that reports several
stages (BUILD, UNIT_TEST, ...) lands as one ``CIRun`` row per stage — that is
what lets the gate ask "did every *required* stage pass" (see §7 of
docs/ci-cd-quality-gates-plan.md).

A :class:`TestCase` is the stable identity of a single test across runs, deduped
on a strict sha256 ``identifier``. A moved/renamed test is intentionally treated
as a NEW test_case — failure history does not follow the rename (the strict-
identity tradeoff, plan §4.2).

A :class:`TestResult` is one row per test case per run — the fastest-growing
table in the system (``N_tests x M_runs``). Raw rows are retention-bounded
(90 days, plan §4.3); the flakiness rollup that survives indefinitely ships as a
SQL view (plan §4.4), not here.

Status / stage / scope fields are plain VARCHAR validated against the module-level
tuples below (no DB enums), matching the ``agent_trace`` convention so
``create_all`` on a fresh DB stays migration-free.
"""

import hashlib

from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    ForeignKey,
    Integer,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Fixed CIStage taxonomy (plan §5 — decided, not free-form). A repository's
# ``required_ci_stages`` is a subset of these; only those gate, others are
# informational.
CI_STAGES = (
    "BUILD",
    "LINT",
    "UNIT_TEST",
    "INTEGRATION_TEST",
    "E2E_TEST",
    "SECURITY_SCAN",
    "COVERAGE",
)

# A run is anchored to exactly one altitude.
CI_RUN_SCOPES = ("issue", "release")

# Lifecycle of a single stage run.
CI_RUN_STATUSES = ("queued", "running", "passed", "failed", "error")

# Per-test outcomes reported from JUnit.
TEST_RESULT_STATUSES = ("passed", "failed", "skipped", "error")

# Gate posture (plan §7.3). ``annotate`` is advisory (records ci_status + a PR
# annotation but lets the transition through); ``block`` makes a failed *required*
# stage hard-block the transition until a human override. Configured as a
# workspace default with a per-repo override; the ultimate fallback is annotate.
CI_GATE_MODES = ("annotate", "block")
CI_GATE_MODE_DEFAULT = "annotate"


def resolve_ci_gate_mode(repository) -> str:
    """Effective gate mode for a repo: repo override → workspace default → annotate."""
    mode = getattr(repository, "ci_gate_mode", None)
    if not mode:
        workspace = getattr(repository, "workspace", None)
        mode = getattr(workspace, "ci_gate_mode", None) if workspace else None
    return mode or CI_GATE_MODE_DEFAULT


def resolve_required_ci_stages(repository) -> list[str]:
    """Stages that gate for this repo (others are informational). Empty ⇒ nothing gates."""
    return list(getattr(repository, "required_ci_stages", None) or [])


def compute_test_identifier(
    file_path: str,
    class_name: str | None,
    test_name: str,
    params: str | None,
) -> str:
    """Strict dedupe key for a test case: ``sha256(file::class::name[params])``.

    Mirrors the spec in plan §4.2. ``class_name``/``params`` collapse to empty
    when absent so the key is stable for unparametrized / module-level tests.
    """
    params_suffix = f"[{params}]" if params else ""
    raw = f"{file_path}::{class_name or ''}::{test_name}{params_suffix}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CIRun(Base):
    """One pipeline stage run, scoped to an issue or a release."""

    __tablename__ = "ci_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Altitude. Exactly one of issue_id / release_id is set (matching `scope`).
    # An issue's own release_id ties an issue-scoped run to a release for the
    # both-rollup release gate (plan §7.2).
    scope = Column(String(16), nullable=False)  # one of CI_RUN_SCOPES
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    release_id = Column(
        UUID(as_uuid=True),
        ForeignKey("releases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Source coordinates.
    commit_sha = Column(String(64), nullable=True, index=True)
    branch = Column(String(255), nullable=True)
    pr_number = Column(Integer, nullable=True)

    # GitHub Actions provenance.
    github_run_id = Column(String(64), nullable=True, index=True)
    github_run_url = Column(String(500), nullable=True)
    workflow = Column(String(255), nullable=True)
    job = Column(String(255), nullable=True)

    # Which stage this row represents, and how it ended.
    stage = Column(String(32), nullable=False)  # one of CI_STAGES
    status = Column(String(16), nullable=False, default="queued", index=True)

    external_ref = Column(String(255), nullable=True, index=True)  # caller idempotency hook

    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    repository = relationship("Repository", backref="ci_runs")
    issue = relationship("Issue", backref="ci_runs")
    release = relationship("Release", backref="ci_runs")
    test_results = relationship(
        "TestResult",
        back_populates="ci_run",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        # Re-POST safety: one row per (github_run_id, job, stage). A re-POST of the
        # same (github_run_id, job) re-upserts each stage in place, so it is also
        # idempotent at the (github_run_id, job) granularity the AC names.
        UniqueConstraint(
            "github_run_id", "job", "stage", name="uq_ci_runs_github_run_job_stage"
        ),
        # Gate lookups: "latest run per stage for this issue / release".
        Index("ix_ci_runs_issue_stage", "issue_id", "stage"),
        Index("ix_ci_runs_release_stage", "release_id", "stage"),
    )

    def __repr__(self) -> str:
        return (
            f"<CIRun(id={self.id}, scope={self.scope}, stage={self.stage}, "
            f"status={self.status})>"
        )


class TestCase(Base):
    """Stable identity of a single test across runs (strict composite key)."""

    __test__ = False  # not a pytest test class despite the Test* name
    __tablename__ = "test_cases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    file_path = Column(String(500), nullable=False)  # repo-relative
    class_name = Column(String(255), nullable=True)
    test_name = Column(String(500), nullable=False)
    params = Column(String(500), nullable=True)  # parametrized cases

    # sha256 hex of "{file_path}::{class_name}::{test_name}[{params}]" — see
    # compute_test_identifier(). Dedupe key within a repository.
    identifier = Column(String(64), nullable=False, index=True)

    first_seen_run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ci_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    repository = relationship("Repository", backref="test_cases")
    results = relationship(
        "TestResult",
        back_populates="test_case",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("repository_id", "identifier", name="uq_test_cases_repo_identifier"),
    )

    def __repr__(self) -> str:
        return f"<TestCase(id={self.id}, identifier={self.identifier[:12]}..., name={self.test_name})>"


class TestResult(Base):
    """One row per test case per run — the failure-history fact table."""

    __test__ = False  # not a pytest test class despite the Test* name
    __tablename__ = "test_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    ci_run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ci_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_case_id = Column(
        UUID(as_uuid=True),
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status = Column(String(16), nullable=False, index=True)  # one of TEST_RESULT_STATUSES
    duration_ms = Column(Integer, nullable=True)
    retries = Column(Integer, nullable=False, default=0)

    failure_type = Column(String(255), nullable=True)
    failure_message = Column(Text, nullable=True)
    stack_trace = Column(Text, nullable=True)  # truncated at ingest

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    ci_run = relationship("CIRun", back_populates="test_results")
    test_case = relationship("TestCase", back_populates="results")

    __table_args__ = (
        # Failure-history query: per test_case, walk results across runs.
        Index("ix_test_results_case_run", "test_case_id", "ci_run_id"),
        # Retention sweep (raw rows pruned at 90 days, plan §4.3).
        Index("ix_test_results_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<TestResult(id={self.id}, case={self.test_case_id}, status={self.status})>"
        )
