"""Builds and reports on an issue (docs/agent-loop-plan.md, step 4).

POST /repos/{owner}/{repo}/issues/{n}/builds                 record a build or report (record_artifact)
GET  /repos/{owner}/{repo}/issues/{n}/builds                 the issue's builds, newest first (list_artifacts)
GET  /repos/{owner}/{repo}/issues/{n}/builds/{id}            one build, with a download link; logs the read (read_artifact)
GET  /repos/{owner}/{repo}/issues/{n}/builds/{id}/file       the file itself (authenticated stream); logs the read
"""
import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import builds, rounds
from ..core.issue_lock import lock_issue

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


class BuildIn(BaseModel):
    kind: str = Field(..., max_length=20, description="apk, aab, ipa, image, preview_url, test_report, screenshot, log, other")
    artifact_id: Optional[str] = Field(None, max_length=80, description="An upload on this issue (attach_artifact first)")
    url: Optional[str] = Field(None, max_length=2000, description="…or a link (a preview deployment)")
    commit: Optional[str] = Field(None, max_length=80, description="What it was built from; default the commit handed to this phase")
    pr: Optional[int] = None
    build_number: Optional[int] = Field(None, ge=1)
    label: Optional[str] = Field(None, max_length=255)
    sha256: Optional[str] = Field(None, max_length=64)
    run_id: Optional[str] = Field(None, max_length=80)


@router.post("/{number}/builds", status_code=201)
async def record_build(owner: str, repo: str, number: int, data: BuildIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    """Register a build or report for the issue's open round with where it came from. A newer build of the
    same kind supersedes the previous one."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    a = builds.record(db, issue, repository, current_user, kind=data.kind, url=data.url, artifact_id=data.artifact_id,
                      commit=data.commit, pr=data.pr, build_number=data.build_number, label=data.label,
                      sha256=data.sha256, run_id=data.run_id)
    db.commit()
    await rounds.flush_events(db, repository, current_user)
    db.refresh(a)
    return builds.build_dict(db, issue, a, owner=owner, repo=repo)


@router.get("/{number}/builds")
async def list_builds(owner: str, repo: str, number: int, round: Optional[int] = Query(None),
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repository, issue = _issue(owner, repo, number, db, current_user)
    out = [builds.build_dict(db, issue, a, owner=owner, repo=repo) for a in builds.builds_of(db, issue)]
    if round is not None:
        out = [b for b in out if b["round"] == round]
    return {"issue_number": issue.number, "builds": out}


def _download_url(db: Session, repository, a) -> Optional[str]:
    from .artifacts import _current_version, _store_for
    from ..models.file import FileAsset
    ver = _current_version(a.file_asset_id, db) if a.file_asset_id else None
    if ver is None or not ver.storage_key:
        return None
    fa = db.get(FileAsset, a.file_asset_id)
    return _store_for(repository, db).presign_get(ver.storage_key, settings.S3_PRESIGN_DOWNLOAD_TTL, fa.name if fa else None)


@router.get("/{number}/builds/{artifact_id}")
async def read_build(owner: str, repo: str, number: int, artifact_id: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """One build or report and how to get it (a presigned link when the store has one, else ``download_path``).
    Logged as read — "read by" on the build."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    a = builds.get_build(db, issue, artifact_id)
    builds.read(db, issue, a, current_user)
    db.commit()
    return {**builds.build_dict(db, issue, a, owner=owner, repo=repo), "download_url": _download_url(db, repository, a)}


@router.get("/{number}/builds/{artifact_id}/file")
async def build_file(owner: str, repo: str, number: int, artifact_id: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """The file itself, for people and agents with access to the project; logged as read."""
    from .artifacts import _current_version, _store_for
    from ..models.file import FileAsset
    repository, issue = _issue(owner, repo, number, db, current_user)
    a = builds.get_build(db, issue, artifact_id)
    ver = _current_version(a.file_asset_id, db) if a.file_asset_id else None
    if ver is None or not ver.storage_key:
        raise HTTPException(status_code=404, detail="This build has no file (it's a link)")
    builds.read(db, issue, a, current_user)
    db.commit()
    fa = db.get(FileAsset, a.file_asset_id)
    name = fa.name if fa else "artifact.bin"
    data = _store_for(repository, db).get_bytes(ver.storage_key)
    return StreamingResponse(io.BytesIO(data), media_type=ver.mime_type or "application/octet-stream",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
