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
    """A document TYPE: its category metadata (name, retrieval bucket) + effective structure
    (workspace override → platform → code default). One concept — category + template unified."""

    category_slug: str
    name: str = ""
    description: str = ""
    context_type: str = "durable_knowledge"   # the retrieval bucket the category carries
    is_builtin: bool = False
    category_id: str | None = None             # set for workspace (custom) categories → editable/deletable
    body_md: str = ""
    sections: list[dict] = Field(default_factory=list)
    is_override: bool = False
    scope_used: str = "code"


class CreateDocumentTypeRequest(BaseModel):
    """Create a document TYPE in one shot — the category (name + retrieval bucket) and, optionally,
    its structure template. Path A: no separate category-creation step."""

    name: str
    default_context_type: str = "durable_knowledge"
    description: str | None = None
    body_md: str = ""
