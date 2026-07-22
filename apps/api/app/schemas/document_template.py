"""Schemas for the document-template authoring API (atlas #372)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DocumentTemplateUpsert(BaseModel):
    """Author/replace a workspace template for a document type — markdown body; sections are
    parsed from it server-side."""

    body_md: str = ""


class DocumentTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_slug: str
    scope: str
    body_md: str
    sections: list[dict] = Field(default_factory=list)
    version: int


class ResolvedStructureResponse(BaseModel):
    """The effective structure for a category (workspace override → platform → code default),
    with whether the workspace has overridden it."""

    category_slug: str
    name: str = ""
    body_md: str = ""
    sections: list[dict] = Field(default_factory=list)
    is_override: bool = False
    scope_used: str = "code"
