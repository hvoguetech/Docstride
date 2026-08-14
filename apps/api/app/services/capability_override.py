"""Resolve whether a built-in capability is overridden by an external command.

A workspace binds a capability (e.g. 'refine') to a Command via ``command_bindings``. When the
capability runs, ``resolve`` returns the bound, enabled Command to dispatch to — repo-scoped binding
first, then workspace-default — or None to run the built-in prompt flow.
(docs/command-overrides-increment-1.md)
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.command import Command, CommandBinding
from ..models.repository import Repository


def resolve(db: Session, repository: Repository, capability: str) -> Optional[Command]:
    """The enabled Command bound to ``capability`` for this repository (repo binding overrides the
    workspace default), or None. Gated by the COMMAND_OVERRIDES_ENABLED kill-switch."""
    if not getattr(settings, "COMMAND_OVERRIDES_ENABLED", True):
        return None
    ws_id = repository.workspace_id
    if ws_id is None:
        return None

    # Repo-scoped binding wins; fall back to the workspace-default (repository_id IS NULL).
    for binding in (
        db.query(CommandBinding)
          .filter(CommandBinding.workspace_id == ws_id,
                  CommandBinding.repository_id == repository.id,
                  CommandBinding.capability == capability,
                  CommandBinding.enabled.is_(True)).first(),
        db.query(CommandBinding)
          .filter(CommandBinding.workspace_id == ws_id,
                  CommandBinding.repository_id.is_(None),
                  CommandBinding.capability == capability,
                  CommandBinding.enabled.is_(True)).first(),
    ):
        if binding is None:
            continue
        cmd = (db.query(Command)
               .filter(Command.id == binding.command_id, Command.enabled.is_(True)).first())
        if cmd is not None:
            return cmd
    return None
