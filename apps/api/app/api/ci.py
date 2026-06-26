"""CI/CD quality-gate API (plan §6).

Two surfaces:

* ``ci_router`` (flat, ``/api/v1/ci``) — the inbound ingest GitHub Actions POSTs
  to. It is authenticated by a **per-repo HMAC signature** over the raw body
  (mirroring the ``agent_webhook`` signing scheme), NOT a user API key, because
  the caller is a pipeline, not a user.
* ``ci_admin_router`` (repo-scoped, ``/api/v1/repos/{owner}/{repo}/ci``) — owner
  endpoints to provision the signing secret and read recent runs. These use the
  normal user/API-key auth + repo-access guard.
"""

import hmac
import hashlib
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Header, Request, status, Query
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.ci import CIRun
from ..schemas.ci import (
    CIRunIngest,
    CIRunIngestResponse,
    CIRunResponse,
    CISecretResponse,
    TestCaseStat,
    TestResultHistoryItem,
)
from ..services.ci_ingest import ingest_ci_run, CIIngestError
from ..services.ci_reporting import test_case_stats, test_case_history, CIReportingError

ci_router = APIRouter()
ci_admin_router = APIRouter()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _repo_by_slug(slug: str, db: Session) -> Repository:
    """Resolve an ``owner/repo`` slug to a Repository (no access check — the HMAC
    signature is the authorization for the ingest path)."""
    if not slug or "/" not in slug:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="repository must be an 'owner/repo' slug",
        )
    owner, name = slug.split("/", 1)
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == name)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    return repository


def _verify_signature(raw_body: bytes, secret: str, header: str | None) -> None:
    """Constant-time HMAC-SHA256 check; header form ``sha256=<hexdigest>``."""
    if not header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing X-CI-Signature header",
        )
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, header):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid signature")


def _get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


# --------------------------------------------------------------------------- #
# Ingest (HMAC-authenticated, flat)
# --------------------------------------------------------------------------- #

@ci_router.post("/runs", response_model=CIRunIngestResponse)
async def ingest_runs(
    request: Request,
    x_ci_signature: str | None = Header(None, alias="X-CI-Signature"),
    db: Session = Depends(get_db),
):
    """Ingest a CI job's stage + test results. Idempotent on (github_run_id, job)."""
    raw_body = await request.body()
    try:
        data = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="body is not valid JSON")

    slug = data.get("repository")
    repository = _repo_by_slug(slug, db)

    if not repository.ci_ingest_secret:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CI ingest not provisioned for this repository (no signing secret set)",
        )
    _verify_signature(raw_body, repository.ci_ingest_secret, x_ci_signature)

    payload = CIRunIngest(**data)  # field validation (422 on bad shape)

    try:
        summary = ingest_ci_run(db, repository, payload)
    except CIIngestError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

    return CIRunIngestResponse(**summary)


# --------------------------------------------------------------------------- #
# Admin (user-authenticated, repo-scoped)
# --------------------------------------------------------------------------- #

@ci_admin_router.post("/secret", response_model=CISecretResponse)
async def generate_ci_secret(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # human-only (rotating a secret)
):
    """(Re)generate the per-repo HMAC secret used to sign POST /api/v1/ci/runs.

    Returned once; rotating it invalidates the previous secret."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    new_secret = "cis_" + secrets.token_urlsafe(32)
    repository.ci_ingest_secret = new_secret
    db.commit()
    return CISecretResponse(repository=f"{owner}/{repo}", ci_ingest_secret=new_secret)


@ci_admin_router.get("/runs", response_model=list[CIRunResponse])
async def list_ci_runs(
    owner: str,
    repo: str,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List recent CI runs for the repository (newest first)."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    runs = (
        db.query(CIRun)
        .filter(CIRun.repository_id == repository.id)
        .order_by(CIRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [CIRunResponse.from_orm(r) for r in runs]


@ci_admin_router.get("/test-cases", response_model=list[TestCaseStat])
async def list_test_case_stats(
    owner: str,
    repo: str,
    scope: str | None = Query(None, pattern="^(issue|release)$"),
    issue_number: int | None = Query(None),
    release_name: str | None = Query(None),
    flaky_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Flakiness rollup / failure history per test_case (c6g.4, plan §8.1)."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    try:
        rows = test_case_stats(
            db, repository,
            scope=scope, issue_number=issue_number, release_name=release_name,
            flaky_only=flaky_only, limit=limit,
        )
    except CIReportingError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    return [TestCaseStat(**r) for r in rows]


@ci_admin_router.get(
    "/test-cases/{test_case_id}/history", response_model=list[TestResultHistoryItem]
)
async def get_test_case_history(
    owner: str,
    repo: str,
    test_case_id: str,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Per-run result history for one test_case (newest first)."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    return [
        TestResultHistoryItem(**r)
        for r in test_case_history(db, repository, test_case_id, limit=limit)
    ]
