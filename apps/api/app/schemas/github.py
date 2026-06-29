"""Schemas for the GitHub App integration (per-workspace install + server-side reads)."""

from typing import Optional

from pydantic import BaseModel, Field


class GitHubInstallStatus(BaseModel):
    """Per-workspace GitHub connection state for the Settings UI — covers BOTH the
    GitHub App install and the OAuth ("Connect with GitHub") path."""
    configured: bool                        # app credentials resolve (workspace config or env)
    connected: bool                         # this workspace has an installation on file
    account_login: Optional[str] = None     # org/user the app is installed on
    account_type: Optional[str] = None      # "Organization" | "User"
    repository_selection: Optional[str] = None  # "all" | "selected"
    install_url: Optional[str] = None        # "Install GitHub App" URL when configured
    # OAuth App ("Connect with GitHub") — the simpler, user-scoped alternative.
    oauth_configured: bool = False           # platform OAuth client id/secret present
    oauth_connected: bool = False            # this workspace has an OAuth token on file
    oauth_login: Optional[str] = None        # the connected GitHub user
    oauth_authorize_url: Optional[str] = None


class GitHubCredentialsUpdate(BaseModel):
    """Per-workspace GitHub App credentials (write-only secrets). None keeps the existing
    value; send an empty string to clear and fall back to the platform env."""
    app_id: Optional[str] = Field(None, max_length=32)
    app_slug: Optional[str] = Field(None, max_length=100)
    client_id: Optional[str] = Field(None, max_length=64)
    client_secret: Optional[str] = None      # write-only
    private_key: Optional[str] = None        # write-only (PEM)
    webhook_secret: Optional[str] = None     # write-only


class GitHubCredentialsStatus(BaseModel):
    app_id: Optional[str] = None
    app_slug: Optional[str] = None
    client_id: Optional[str] = None
    has_client_secret: bool = False
    has_private_key: bool = False
    has_webhook_secret: bool = False
    using_workspace_config: bool = False     # True if any field is set on the workspace (vs env)


class GitHubRepo(BaseModel):
    """A repository the installation can see — the picker for issue↔repo linking."""
    id: int
    full_name: str                           # owner/repo
    owner: str
    name: str
    private: bool = False
    html_url: Optional[str] = None
    description: Optional[str] = None
    default_branch: Optional[str] = None
    language: Optional[str] = None


class GitHubPR(BaseModel):
    number: int
    title: str
    state: str
    html_url: Optional[str] = None
    author: Optional[str] = None
    branch: Optional[str] = None             # head ref
    base: Optional[str] = None               # base ref
    draft: bool = False
    merged_at: Optional[str] = None
    created_at: Optional[str] = None


class GitHubBranch(BaseModel):
    name: str
    sha: Optional[str] = None
    protected: bool = False


class GitHubRepoLinkStatus(BaseModel):
    """Repo-scoped GitHub state for the issue PR/branch picker."""
    connected: bool                          # the repo's workspace has the App installed
    linked: bool                             # this repo has a github_owner/repo link
    github_owner: Optional[str] = None
    github_repo: Optional[str] = None
    github_default_branch: Optional[str] = None
