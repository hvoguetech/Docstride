"""Connected repositories — an existing GitHub repo attached in builder mode (atlas #303, epic #302).

When a user attaches an existing repo, we store the connection: which GitHub App installation grants
access (mint short-lived tokens on demand — #306), the repo's identity, the **detected run recipe**
(how to build/run it — #304) with its confidence, the scan/index lifecycle, and the **warm VM** we
reuse across iterations (#308 — our Freestyle plan has no snapshots, so cold re-provision is slow).

Additive: this is new state alongside a repository. It changes nothing the spec workflow reads or
writes (the isolation guarantee — docs/attach-existing-repo-builder-plan.md §9/§10).
"""

import uuid

from sqlalchemy import BigInteger, Column, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from ..core.database import Base

# Scan → confirm lifecycle (recipe detection, then the human-confirm gate).
SCAN_STATUSES = ("pending", "scanning", "detected", "confirmed", "failed")
# Code-index lifecycle (for the enhance/understand side — #302 P3).
INDEX_STATUSES = ("pending", "indexing", "indexed", "failed")


class ConnectedRepo(Base):
    __tablename__ = "connected_repos"
    __table_args__ = (
        # One connection per repository.
        UniqueConstraint("repository_id", name="uq_connected_repos_repository"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True,
    )

    # GitHub App installation that grants access to this repo (#306) + the repo's identity.
    installation_id = Column(BigInteger, nullable=True, index=True)
    github_full_name = Column(String(255), nullable=True)   # "owner/repo"
    default_branch = Column(String(255), nullable=True)

    # Detected run recipe (#304) + confidence. JSONB so the recipe schema can evolve migration-free.
    run_recipe = Column(JSONB, nullable=True)
    recipe_confidence = Column(Float, nullable=True)

    scan_status = Column(String(20), nullable=False, server_default="pending")
    index_status = Column(String(20), nullable=False, server_default="pending")

    # Warm VM reused across iterations (#308) — avoids cold re-provision (no snapshots on this plan).
    active_vm_id = Column(String(255), nullable=True)

    # User-supplied env/secrets for the preview (#302 P2), Fernet-encrypted JSON ({KEY: value}).
    # Merged with the provisioned Neon DATABASE_URL and injected into the VM; never stored plaintext,
    # never sent back to the client (only which keys are set).
    env_values_enc = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)
