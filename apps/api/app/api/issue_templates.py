"""Issue templates of a project.

GET    /repos/{owner}/{repo}/issue-templates
POST   /repos/{owner}/{repo}/issue-templates
PATCH  /repos/{owner}/{repo}/issue-templates/{id}
DELETE /repos/{owner}/{repo}/issue-templates/{id}

Anyone who can open the project can read and edit them, like labels.
"""
import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.issue import IssuePriority, Label
from ..models.issue_template import IssueTemplate
from ..models.user import User
from ..schemas.issue import _priority_alias, _valid_issue_type
from .issues import get_repository_or_404

router = APIRouter()


class TemplateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    title: str = Field("", max_length=255)
    body: str = ""
    type: str = "task"
    priority: IssuePriority = IssuePriority.NORMAL
    estimate: Optional[int] = Field(None, ge=0, le=100)
    label_ids: List[uuid.UUID] = []

    _v_type = field_validator("type")(_valid_issue_type)
    _v_priority = field_validator("priority", mode="before")(_priority_alias)

    @field_validator("name")
    @classmethod
    def _named(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Give the template a name")
        return v.strip()


def _out(t: IssueTemplate) -> dict:
    return {"id": str(t.id), "name": t.name, "title": t.title, "body": t.body, "type": t.type,
            "priority": t.priority, "estimate": t.estimate, "label_ids": t.label_ids or []}


def _apply(db: Session, t: IssueTemplate, data: TemplateIn) -> None:
    clash = db.query(IssueTemplate).filter(IssueTemplate.repository_id == t.repository_id,
                                           func.lower(IssueTemplate.name) == data.name.lower())
    if t.id is not None:
        clash = clash.filter(IssueTemplate.id != t.id)
    if clash.first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A template with this name already exists")
    mine = {str(row.id) for row in db.query(Label.id).filter(Label.repository_id == t.repository_id)}
    t.name, t.title, t.body = data.name, data.title, data.body
    t.type, t.priority, t.estimate = data.type, data.priority.value, data.estimate
    t.label_ids = [str(i) for i in data.label_ids if str(i) in mine]   # only this project's labels


def _get(db: Session, repository_id, template_id: uuid.UUID) -> IssueTemplate:
    t = db.query(IssueTemplate).filter(IssueTemplate.id == template_id,
                                       IssueTemplate.repository_id == repository_id).first()
    if t is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return t


@router.get("")
async def list_templates(owner: str, repo: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    rows = (db.query(IssueTemplate).filter(IssueTemplate.repository_id == repository.id)
            .order_by(func.lower(IssueTemplate.name)).all())
    return {"templates": [_out(t) for t in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_template(owner: str, repo: str, data: TemplateIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    t = IssueTemplate(repository_id=repository.id, created_by_id=current_user.id)
    _apply(db, t, data)
    db.add(t)
    db.commit()
    db.refresh(t)
    return _out(t)


@router.patch("/{template_id}")
async def update_template(owner: str, repo: str, template_id: uuid.UUID, data: TemplateIn,
                          db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    t = _get(db, repository.id, template_id)
    _apply(db, t, data)
    db.commit()
    db.refresh(t)
    return _out(t)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(owner: str, repo: str, template_id: uuid.UUID, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)) -> None:
    repository = get_repository_or_404(owner, repo, db, current_user)
    db.delete(_get(db, repository.id, template_id))
    db.commit()
