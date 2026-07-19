"""Run recipe — how to build/run an attached repo (atlas #304, epic #302).

The scan detector (``repo_scan.detect_recipe``) produces this from a repo's files; ``freestyle-svc``
consumes it OPTIONALLY — absent → today's ``project_type`` + stack-defaults path (unchanged). The
``confidence`` + ``notes`` drive the user-confirm gate before we spend VM minutes. See
docs/attach-existing-repo-builder-plan.md §7.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class EnvSpec(BaseModel):
    # Env var names the app needs (from .env.example / referenced in config). Values are the user's
    # to supply — we never guess secrets; missing ones surface at the confirm gate.
    required: list[str] = Field(default_factory=list)


class DatabaseSpec(BaseModel):
    needed: bool = False
    provider: Optional[str] = None       # what we provision (P2): "neon"
    migrate: Optional[str] = None        # migration command, if detected (run after DB is wired)


class RunRecipe(BaseModel):
    project_type: str = "other"          # nextjs | node | python | java-spring-boot | other
    runtimes: list[str] = Field(default_factory=list)   # freestyle `with` builders, e.g. ["node@20"]
    subdir: str = "."                    # monorepo app root the commands run in
    package_manager: Optional[str] = None
    install: Optional[str] = None
    build: Optional[str] = None          # optional pre-dev step (codegen/build)
    dev: Optional[str] = None            # long-running dev-server command
    port: int = 3000
    env: EnvSpec = Field(default_factory=EnvSpec)
    database: DatabaseSpec = Field(default_factory=DatabaseSpec)
    confidence: float = 0.0              # 0..1 — low ⇒ ask the user to confirm/fill in
    notes: list[str] = Field(default_factory=list)   # provenance + caveats shown at the confirm gate
