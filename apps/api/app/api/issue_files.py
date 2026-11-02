"""Versioned issue files and "built from" snapshots (docs/agent-work-journal-plan.md, part I).
Mounted at /repos/{owner}/{repo}/issues.

API-key callable: agents list and read files (every read is logged). Uploading is open to anyone with
repo access; deprecating / restoring a file is human-only (gated in the service)."""

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import issue_files

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


class DeprecateIn(BaseModel):
    reason: str = Field(..., min_length=1, max_length=2000)


@router.get("/{number}/files")
async def list_files(owner: str, repo: str, number: int, include_history: bool = Query(False),
                     peek: bool = Query(False), db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """The issue's current files (newest version of each). include_history adds superseded and
    deprecated versions; changed_since_last_look lists what changed since the caller last listed."""
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.list_files(db, issue, current_user, owner, repo, include_history=include_history, peek=peek)


@router.post("/{number}/files", status_code=201)
async def upload_file(owner: str, repo: str, number: int, file: UploadFile = File(...),
                      note: Optional[str] = Form(None), mode: Optional[str] = Form(None),
                      replaces: Optional[str] = Form(None), db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """Upload a file to the issue. A same-name file → 409 unless mode is new_version or separate."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    data = await file.read()
    return issue_files.upload(db, repository, issue, current_user, filename=file.filename or "file",
                              content_type=file.content_type, data=data, note=note, mode=mode,
                              replaces=replaces, owner=owner, repo=repo)


@router.post("/{number}/files/{file_id}/versions", status_code=201)
async def upload_version(owner: str, repo: str, number: int, file_id: str, file: UploadFile = File(...),
                         note: Optional[str] = Form(None), db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Upload a new version of a file; the previous version becomes superseded (kept)."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    data = await file.read()
    return issue_files.new_version(db, repository, issue, current_user, file_id, filename=file.filename,
                                   content_type=file.content_type, data=data, note=note, owner=owner, repo=repo)


@router.get("/{number}/files/{file_id}")
async def file_history(owner: str, repo: str, number: int, file_id: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    """Every version of one file, newest first, with who read each."""
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.history(db, issue, file_id, owner, repo)


@router.get("/{number}/files/{file_id}/read")
async def read_file(owner: str, repo: str, number: int, file_id: str, run_id: Optional[str] = Query(None),
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    """A text file's content inline (≤200 KB), else a download link. The read is logged."""
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.read_file(db, issue, current_user, file_id, owner, repo, run_id=run_id)


@router.post("/{number}/files/{file_id}/deprecate")
async def deprecate_file(owner: str, repo: str, number: int, file_id: str, data: DeprecateIn,
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.set_status(db, issue, current_user, file_id, deprecate=True, reason=data.reason,
                                  owner=owner, repo=repo)


@router.post("/{number}/files/{file_id}/restore")
async def restore_file(owner: str, repo: str, number: int, file_id: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.set_status(db, issue, current_user, file_id, deprecate=False, reason=None,
                                  owner=owner, repo=repo)


@router.get("/{number}/built-from")
async def built_from(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """'Built from' snapshots for the issue's PRs, commits and hand-offs, newest first, each flagged
    when one of its inputs has a newer version now."""
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return issue_files.snapshots(db, issue)
