"""Schemas for Notes (atlas #170)."""

from datetime import datetime
from typing import Optional, List
import uuid

from pydantic import BaseModel, Field


class NoteCreate(BaseModel):
    title: Optional[str] = Field(None, max_length=512)
    body: str = Field(..., min_length=1)
    tags: List[str] = Field(default_factory=list)
    is_shared: bool = False
    source: Optional[str] = None
    # Optional links.
    issue_number: Optional[int] = None
    doc_id: Optional[uuid.UUID] = None
    pr_url: Optional[str] = Field(None, max_length=1024)


class NoteUpdate(BaseModel):
    """All fields optional — only provided fields are changed."""
    title: Optional[str] = Field(None, max_length=512)
    body: Optional[str] = Field(None, min_length=1)
    tags: Optional[List[str]] = None
    is_shared: Optional[bool] = None
    issue_number: Optional[int] = None
    doc_id: Optional[uuid.UUID] = None
    pr_url: Optional[str] = Field(None, max_length=1024)
