"""Initial schema with ltree extension and all tables

Revision ID: 001
Revises:
Create Date: 2024-01-01 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from app.models.ltree_type import LTREE

# revision identifiers
revision = '001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create initial schema."""

    # Enable ltree extension
    op.execute('CREATE EXTENSION IF NOT EXISTS ltree')

    # Create custom enums
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE repositoryvisibility AS ENUM ('public', 'private');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE issuestate AS ENUM ('open', 'closed');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE issuepriority AS ENUM ('low', 'normal', 'high', 'critical');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE groupstate AS ENUM ('open', 'closed');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE releasestate AS ENUM ('planned', 'in_progress', 'released', 'cancelled');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE projectstate AS ENUM ('open', 'closed');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Create users table
    op.create_table('users',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('username', sa.String(20), nullable=False, unique=True, index=True),
        sa.Column('email', sa.String(255), nullable=False, unique=True, index=True),
        sa.Column('password_hash', sa.String(255), nullable=False),
        sa.Column('avatar_url', sa.Text, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create repositories table
    op.create_table('repositories',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('owner_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('name', sa.String(100), nullable=False, index=True),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('visibility', postgresql.ENUM('public', 'private', name='repositoryvisibility', create_type=False), nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('owner_id', 'name', name='uq_repository_owner_name')
    )

    # Create labels table
    op.create_table('labels',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('name', sa.String(50), nullable=False, index=True),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('color', sa.String(7), nullable=False, default='#64748B'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create milestones table
    op.create_table('milestones',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('state', postgresql.ENUM('open', 'closed', name='issuestate', create_type=False), nullable=False, index=True),
        sa.Column('due_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create groups table
    op.create_table('groups',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('parent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('groups.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('kind', sa.String(50), nullable=True),
        sa.Column('color', sa.String(7), nullable=True),
        sa.Column('state', postgresql.ENUM('open', 'closed', name='groupstate', create_type=False), nullable=False, index=True),
        sa.Column('position', sa.Integer, nullable=False, default=0),
        sa.Column('path', LTREE, nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create releases table
    op.create_table('releases',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('name', sa.String(100), nullable=False, index=True),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('state', postgresql.ENUM('planned', 'in_progress', 'released', 'cancelled', name='releasestate', create_type=False), nullable=False, index=True),
        sa.Column('target_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('repository_id', 'name', name='uq_release_repository_name')
    )

    # Create issues table
    op.create_table('issues',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('number', sa.Integer, nullable=False, index=True),
        sa.Column('title', sa.String(255), nullable=False, index=True),
        sa.Column('body', sa.Text, nullable=True),
        sa.Column('state', postgresql.ENUM('open', 'closed', name='issuestate', create_type=False), nullable=False, index=True),
        sa.Column('priority', postgresql.ENUM('low', 'normal', 'high', 'critical', name='issuepriority', create_type=False), nullable=False, index=True),
        sa.Column('author_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('milestone_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('milestones.id', ondelete='SET NULL'), nullable=True, index=True),
        sa.Column('release_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('releases.id', ondelete='SET NULL'), nullable=True, index=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create comments table
    op.create_table('comments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('author_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('body', sa.Text, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create projects table
    op.create_table('projects',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('state', postgresql.ENUM('open', 'closed', name='projectstate', create_type=False), nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create project_columns table
    op.create_table('project_columns',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('project_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('position', sa.Integer, nullable=False, default=0),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create project_cards table
    op.create_table('project_cards',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('column_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('project_columns.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('note', sa.Text, nullable=True),
        sa.Column('position', sa.Integer, nullable=False, default=0),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create folders table
    op.create_table('folders',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('parent_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('folders.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('path', LTREE, nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('parent_id', 'name', name='uq_folder_parent_name')
    )

    # Create documents table
    op.create_table('documents',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('folder_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('folders.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('title', sa.String(255), nullable=False, index=True),
        sa.Column('author_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create document_revisions table
    op.create_table('document_revisions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('document_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('documents.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('revision_number', sa.Integer, nullable=False, index=True),
        sa.Column('editor_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('content_json', sa.JSON, nullable=False),
        sa.Column('content_html', sa.Text, nullable=False),
        sa.Column('content_text', sa.Text, nullable=False),
        sa.Column('summary', sa.String(500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('document_id', 'revision_number', name='uq_document_revision_number')
    )

    # Add current_revision_id to documents table
    op.add_column('documents',
        sa.Column('current_revision_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('document_revisions.id'), nullable=True, index=True)
    )

    # Create file_assets table
    op.create_table('file_assets',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('folder_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('folders.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('name', sa.String(255), nullable=False, index=True),
        sa.Column('uploader_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Create file_versions table
    op.create_table('file_versions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('file_asset_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('file_assets.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('version_number', sa.Integer, nullable=False, index=True),
        sa.Column('storage_key', sa.String(500), nullable=False, unique=True, index=True),
        sa.Column('mime_type', sa.String(100), nullable=False),
        sa.Column('size_bytes', sa.BigInteger, nullable=False),
        sa.Column('checksum', sa.String(64), nullable=False, index=True),
        sa.Column('uploader_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False, index=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('file_asset_id', 'version_number', name='uq_file_version_number')
    )

    # Add current_version_id to file_assets table
    op.add_column('file_assets',
        sa.Column('current_version_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('file_versions.id'), nullable=True, index=True)
    )

    # Create junction tables for many-to-many relationships
    op.create_table('issue_labels',
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('label_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('labels.id', ondelete='CASCADE'), primary_key=True)
    )

    op.create_table('issue_assignees',
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('assignee_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    )

    op.create_table('issue_groups',
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('group_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('groups.id', ondelete='CASCADE'), primary_key=True)
    )

    op.create_table('issue_documents',
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('document_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
    )

    op.create_table('issue_files',
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('file_asset_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('file_assets.id', ondelete='CASCADE'), primary_key=True)
    )

    op.create_table('document_references',
        sa.Column('document_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('referenced_document_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('documents.id', ondelete='CASCADE'), primary_key=True)
    )

    # Create indexes for ltree path queries
    op.execute('CREATE INDEX idx_groups_path_gist ON groups USING GIST(path)')
    op.execute('CREATE INDEX idx_folders_path_gist ON folders USING GIST(path)')

    # Create full-text search indexes
    op.execute('''
        CREATE INDEX idx_issues_search ON issues
        USING GIN(to_tsvector('english', title || ' ' || COALESCE(body, '')))
    ''')

    op.execute('''
        CREATE INDEX idx_documents_search ON document_revisions
        USING GIN(to_tsvector('english', title || ' ' || content_text))
    ''')


def downgrade() -> None:
    """Drop all tables and extensions."""

    # Drop all tables in reverse dependency order
    op.drop_table('document_references')
    op.drop_table('issue_files')
    op.drop_table('issue_documents')
    op.drop_table('issue_groups')
    op.drop_table('issue_assignees')
    op.drop_table('issue_labels')
    op.drop_table('file_versions')
    op.drop_table('file_assets')
    op.drop_table('document_revisions')
    op.drop_table('documents')
    op.drop_table('folders')
    op.drop_table('project_cards')
    op.drop_table('project_columns')
    op.drop_table('projects')
    op.drop_table('comments')
    op.drop_table('issues')
    op.drop_table('releases')
    op.drop_table('groups')
    op.drop_table('milestones')
    op.drop_table('labels')
    op.drop_table('repositories')
    op.drop_table('users')

    # Drop enums
    op.execute('DROP TYPE IF EXISTS projectstate')
    op.execute('DROP TYPE IF EXISTS releasestate')
    op.execute('DROP TYPE IF EXISTS groupstate')
    op.execute('DROP TYPE IF EXISTS issuepriority')
    op.execute('DROP TYPE IF EXISTS issuestate')
    op.execute('DROP TYPE IF EXISTS repositoryvisibility')

    # Drop extension (be careful with this in production)
    op.execute('DROP EXTENSION IF EXISTS ltree')