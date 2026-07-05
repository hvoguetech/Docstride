"""GitHub App integration models (tokenless): per-workspace App config + install.

One GitHub App (ours, or a workspace's own when configured): a workspace owner installs
it via GitHub's portal, picks repos, and GitHub redirects back with an ``installation_id``.
We store the installation per workspace and mint short-lived installation tokens on demand
(RS256 JWT signed with the App private key) — no PAT, no long-lived secret in the browser.

Mirrors the Slack pattern: ``WorkspaceGitHubConfig`` ≈ WorkspaceSlackConfig (per-workspace
app credentials), ``WorkspaceGitHubInstall`` ≈ WorkspaceSlackInstall (the install + id we
authenticate as). Any config field left blank falls back to the platform env.
"""

import uuid

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, BigInteger, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base


class WorkspaceGitHubConfig(Base):
    """Per-workspace GitHub App credentials (configurable in Settings; encrypted).

    Each workspace can run its own GitHub App — its app id + private key sign the
    installation-token JWT, its client id/secret back the install URL, and its webhook
    secret verifies inbound events. Any field left blank falls back to the platform env
    (GITHUB_APP_ID / _PRIVATE_KEY / _CLIENT_ID / _CLIENT_SECRET / _WEBHOOK_SECRET / _SLUG).
    """

    __tablename__ = "workspace_github_config"

    # Uniqueness comes from the named constraint in __table_args__ (matching the migration,
    # which pairs it with a plain non-unique index); the column just carries index=True.
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_github_config_workspace"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    app_id = Column(String(32), nullable=True)
    app_slug = Column(String(100), nullable=True)        # github.com/apps/<slug> for the install URL
    client_id = Column(String(64), nullable=True)
    client_secret_enc = Column(Text, nullable=True)      # Fernet-encrypted
    private_key_enc = Column(Text, nullable=True)        # Fernet-encrypted PEM
    webhook_secret_enc = Column(Text, nullable=True)     # Fernet-encrypted
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace", backref="github_config")

    def __repr__(self) -> str:
        return f"<WorkspaceGitHubConfig(workspace={self.workspace_id}, app_id={self.app_id})>"


class WorkspaceGitHubInstall(Base):
    """A GitHub App installation bound to a workspace.

    The owner authorizes the App into their org/user account; GitHub gives us an
    ``installation_id`` (the thing we mint tokens for). One install per workspace AND
    per GitHub installation. Inbound webhooks route to the workspace by ``installation_id``.
    """

    __tablename__ = "workspace_github_installs"

    # Uniqueness on workspace_id and installation_id comes from the named constraints in
    # __table_args__ (matching the migration, which pairs each with a plain non-unique index).
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_github_installs_workspace"),
        UniqueConstraint("installation_id", name="uq_workspace_github_installs_installation"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    installation_id = Column(BigInteger, nullable=False, index=True)
    account_login = Column(String(255), nullable=True)   # org/user the app is installed on
    account_type = Column(String(32), nullable=True)     # "Organization" | "User"
    account_id = Column(BigInteger, nullable=True)
    target_type = Column(String(32), nullable=True)
    repository_selection = Column(String(16), nullable=True)  # "all" | "selected"
    installed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    raw = Column(JSONB, nullable=True)                   # installation payload (no secrets)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace", backref="github_install")
    installed_by = relationship("User")

    def __repr__(self) -> str:
        return (f"<WorkspaceGitHubInstall(workspace={self.workspace_id}, "
                f"installation_id={self.installation_id}, account={self.account_login})>")


class WorkspaceGitHubOAuth(Base):
    """A user-scoped GitHub OAuth connection for a workspace (the "Connect with GitHub"
    path — the Gmail-style alternative to installing the App).

    The workspace owner authorizes our OAuth App; we store the resulting user access
    token (encrypted) and act AS that user to list their repos / read PRs. One per
    workspace. Token resolution prefers an App install over this when both exist."""

    __tablename__ = "workspace_github_oauth"

    # Uniqueness comes from the named constraint in __table_args__ (matching the migration,
    # which pairs it with a plain non-unique index); the column just carries index=True.
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_github_oauth_workspace"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    github_login = Column(String(255), nullable=True)    # the authorizing GitHub user
    github_user_id = Column(BigInteger, nullable=True)
    access_token_enc = Column(Text, nullable=False)      # Fernet-encrypted OAuth access token
    scope = Column(Text, nullable=True)                  # granted scopes (comma-sep)
    connected_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace", backref="github_oauth")
    connected_by = relationship("User")

    def __repr__(self) -> str:
        return f"<WorkspaceGitHubOAuth(workspace={self.workspace_id}, login={self.github_login})>"
