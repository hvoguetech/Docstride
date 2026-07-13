"""Cross-reference models for linking issues, documents, and files."""

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


# Issue-Document relationships
issue_document_table = Table(
    'issue_documents',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)

# Issue-Folder relationships (atlas #255): attach a whole folder to an issue; its docs
# (recursively, incl. sub-folders) resolve live, so docs added later show up automatically.
issue_folder_table = Table(
    'issue_folders',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('folder_id', UUID(as_uuid=True), ForeignKey('folders.id', ondelete='CASCADE'), primary_key=True)
)

# Issue-File relationships
issue_file_table = Table(
    'issue_files',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('file_asset_id', UUID(as_uuid=True), ForeignKey('file_assets.id', ondelete='CASCADE'), primary_key=True)
)

# Document-Document references (for backlink graph)
document_reference_table = Table(
    'document_references',
    Base.metadata,
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True),
    Column('referenced_document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)

# Project-Document relationships
project_document_table = Table(
    'project_documents',
    Base.metadata,
    Column('project_id', UUID(as_uuid=True), ForeignKey('projects.id', ondelete='CASCADE'), primary_key=True),
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)

# Release-Document relationships
release_document_table = Table(
    'release_documents',
    Base.metadata,
    Column('release_id', UUID(as_uuid=True), ForeignKey('releases.id', ondelete='CASCADE'), primary_key=True),
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)

# Milestone-Document relationships
milestone_document_table = Table(
    'milestone_documents',
    Base.metadata,
    Column('milestone_id', UUID(as_uuid=True), ForeignKey('milestones.id', ondelete='CASCADE'), primary_key=True),
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)

# Group-Document relationships
group_document_table = Table(
    'group_documents',
    Base.metadata,
    Column('group_id', UUID(as_uuid=True), ForeignKey('groups.id', ondelete='CASCADE'), primary_key=True),
    Column('document_id', UUID(as_uuid=True), ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
)