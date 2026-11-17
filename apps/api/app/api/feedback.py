"""Feedback items on an issue (docs/agent-loop-plan.md, step 5).

GET   /repos/{owner}/{repo}/issues/{n}/feedback-items                the items, open first, with "3 of 4 addressed · 1 blocker open"
POST  /repos/{owner}/{repo}/issues/{n}/feedback-items                give feedback (add_feedback)
POST  /repos/{owner}/{repo}/issues/{n}/feedback-items/{id}/address   addressed / won't fix, with what resolved it (address_feedback)
PATCH /repos/{owner}/{repo}/issues/{n}/feedback-items/{id}           a person changes severity or reopens it
DELETE /repos/{owner}/{repo}/issues/{n}/feedback-items/{id}/attachments/{attachment_id}   the note's author removes a file

A note carries up to 5 files: upload each with POST /repos/{owner}/{repo}/attachments, then send the ids as
``attachment_ids`` when giving the feedback.
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import feedback
from ..core.issue_lock import lock_issue

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


class FeedbackIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=8000, description="What should change")
    severity: str = Field("should", description="A feedback type's key: blocker | should | nit, or a type the workspace added")
    artifact_id: Optional[str] = Field(None, max_length=80, description="About a build on this issue")
    ac: Optional[str] = Field(None, max_length=80, description="…or an acceptance criterion (id or ref, e.g. AC-2)")
    file: Optional[str] = Field(None, max_length=500, description="…or a file in the code")
    line: Optional[int] = Field(None, ge=1)
    attachment_ids: list[str] = Field(default_factory=list, max_length=20,
                                      description="Files to attach (up to 5): ids from POST /repos/{owner}/{repo}/attachments")


class AddressIn(BaseModel):
    status: str = Field("addressed", description="addressed | wont_fix")
    commit: Optional[str] = Field(None, max_length=80)
    pr: Optional[int] = Field(None, ge=1)
    artifact_id: Optional[str] = Field(None, max_length=80, description="The build with the fix")
    note: Optional[str] = Field(None, max_length=2000, description="How, or why not (required for won't fix)")


class FeedbackPatch(BaseModel):
    severity: Optional[str] = None
    status: Optional[str] = Field(None, description="open | needs_more | addressed | wont_fix")
    note: Optional[str] = Field(None, max_length=2000)


@router.get("/{number}/feedback-items")
async def list_items(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    _repository, issue = _issue(owner, repo, number, db, current_user)
    return feedback.list_view(db, issue, current_user)


@router.post("/{number}/feedback-items", status_code=201)
async def add_item(owner: str, repo: str, number: int, data: FeedbackIn, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """Give feedback on the issue — about a build, an acceptance criterion, a file and line, or in general.

    ``severity`` is a feedback type's key (the workspace's list; blocker / should / nit by default). A person's
    note of a type that sends back, added while the round waits for review, sends the work back and opens the
    next round — ``sent_back`` is that round's number, else null. Under the issue lock, so when two people do
    this at once exactly one new round opens and the other note joins it."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    it = feedback.add(db, issue, current_user, body=data.body, severity=data.severity, artifact_id=data.artifact_id,
                      ac=data.ac, file=data.file, line=data.line, attachment_ids=data.attachment_ids)
    sent_back = feedback.maybe_send_back(db, repository, issue, current_user, it)
    db.commit()
    db.refresh(it)
    return {"item": feedback.item_dict(db, it), "summary": feedback.summary(db, issue), "sent_back": sent_back}


@router.post("/{number}/feedback-items/{item_id}/address")
async def address_item(owner: str, repo: str, number: int, item_id: str, data: AddressIn = AddressIn(),
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    """Mark a feedback item addressed (with the commit / PR / build that did it) or won't fix (say why)."""
    _repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    it = feedback.address(db, issue, current_user, item_id, status=data.status, commit=data.commit, pr=data.pr,
                          artifact_id=data.artifact_id, note=data.note)
    db.commit()
    db.refresh(it)
    return {"item": feedback.item_dict(db, it), "summary": feedback.summary(db, issue)}


@router.delete("/{number}/feedback-items/{item_id}/attachments/{attachment_id}")
async def remove_item_attachment(owner: str, repo: str, number: int, item_id: str, attachment_id: str,
                                 db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user_or_api_key)):
    """The person who wrote a note takes one of its files off, while the note is still open."""
    _repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    it = feedback.remove_attachment(db, issue, current_user, item_id, attachment_id)
    db.commit()
    db.refresh(it)
    return {"item": feedback.item_dict(db, it), "summary": feedback.summary(db, issue)}


@router.patch("/{number}/feedback-items/{item_id}")
async def update_item(owner: str, repo: str, number: int, item_id: str, data: FeedbackPatch,
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    it = feedback.update(db, issue, current_user, item_id, severity=data.severity, status=data.status, note=data.note)
    db.commit()
    db.refresh(it)
    return {"item": feedback.item_dict(db, it), "summary": feedback.summary(db, issue)}
