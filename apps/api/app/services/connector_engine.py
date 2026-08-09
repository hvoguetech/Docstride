"""ConnectorEngine port (atlas #538) — the swappable boundary for the embedded connector engine.

Mirrors the RunEngine port for agents. Everything the rest of atlas needs from a connector engine —
provision a tenant, manage connections, discover a piece's actions, run an action, and expose the
agent tool-surface — goes through THIS interface, so a different engine (or our own AP fork) is a
one-adapter swap. The AP-native coupling (the per-project MCP the agent consumes) is isolated to
``agent_tool_surface`` in the AP implementation.

Today there is one engine: ``ActivepiecesEngine`` (delegates to ``activepieces_client`` +
``connector_provisioning``; no behaviour change). ``connector_connections.engine`` records which
engine owns a row, so multiple engines can coexist; ``resolve_connector_engine(row.engine)`` routes.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Optional

from sqlalchemy.orm import Session

from ..models.connector_connection import ConnectorConnection
from ..models.workspace import Workspace


class ConnectorEngine(ABC):
    """A pluggable connector engine. Method contracts are engine-agnostic; the return shape of
    ``run_action`` (``{ok, output, data, error}``) is the stable contract consumers depend on."""

    name: str = ""

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def ensure_tenant(self, db: Session, ws: Workspace) -> str:
        """Provision (create/adopt) the workspace's engine tenant and return its native ref."""

    @abstractmethod
    def list_pieces(self) -> list[dict]:
        """Raw connector catalog (the API layer shapes + applies the allow-list)."""

    @abstractmethod
    def list_actions(self, db: Session, ws: Workspace, connection: ConnectorConnection) -> list[dict]:
        """A connection's piece actions + input schema, for the config panel."""

    @abstractmethod
    def create_connection(self, db: Session, ws: Workspace, *, connector_key: str, piece_name: str,
                          display_name: str, auth_type: str, fields: dict,
                          created_by_id) -> ConnectorConnection:
        """Create a form-based connection. ``auth_type`` ∈ SECRET_TEXT / CUSTOM_AUTH / BASIC_AUTH;
        ``fields`` are the credential form values keyed by field name."""

    @abstractmethod
    def create_oauth2_connection(self, db: Session, ws: Workspace, *, connector_key: str,
                                 piece_name: str, display_name: str, client_id: str, client_secret: str,
                                 code: str, redirect_url: str, scope: str,
                                 authorization_method: Optional[str] = None,
                                 code_verifier: Optional[str] = None, created_by_id=None) -> ConnectorConnection:
        """Create an OAUTH2 connection from a completed consent (``code`` + client creds). The engine
        exchanges the code for tokens and stores them; we keep only a reference."""

    @abstractmethod
    def list_connections(self, db: Session, ws: Workspace) -> list[ConnectorConnection]: ...

    @abstractmethod
    def delete_connection(self, db: Session, ws: Workspace, connection: ConnectorConnection) -> None: ...

    @abstractmethod
    def run_action(self, db: Session, ws: Workspace, connection: ConnectorConnection,
                   action_name: str, input: Optional[dict] = None) -> dict:
        """Run one action deterministically. Returns ``{ok, output, data, error}``."""

    @abstractmethod
    def agent_tool_surface(self, db: Session, ws: Workspace) -> Optional[dict]:
        """The agent-run tool-source config for this workspace (the AP-native MCP coupling lives
        here), or ``None`` when connector agents are off / the engine isn't configured."""

    @property
    @abstractmethod
    def agent_allowed_tools(self) -> list[str]: ...


class ActivepiecesEngine(ConnectorEngine):
    """Activepieces CE implementation — delegates to the existing AP client + provisioning."""

    name = "activepieces"

    def is_configured(self) -> bool:
        from . import activepieces_client as ap
        return ap.is_configured()

    def ensure_tenant(self, db: Session, ws: Workspace) -> str:
        from . import connector_provisioning as cp
        return cp.get_or_create_ap_project(db, ws)

    def list_pieces(self) -> list[dict]:
        from . import activepieces_client as ap
        return ap.list_pieces()

    def list_actions(self, db: Session, ws: Workspace, connection: ConnectorConnection) -> list[dict]:
        from . import activepieces_client as ap
        return ap.get_piece_actions(connection.piece_name)

    def _record(self, db: Session, ws: Workspace, *, connector_key: str, piece_name: str,
                display_name: str, created: dict, external_id: str, created_by_id) -> ConnectorConnection:
        """Persist our mapping row for an already-created AP connection (the tenant boundary)."""
        ce_id = str(created.get("id") or "")
        row = ConnectorConnection(
            workspace_id=ws.id, connector_key=connector_key, piece_name=piece_name,
            display_name=display_name, ce_connection_id=ce_id, ce_external_id=external_id,
            engine=self.name, native_ref=ce_id, created_by_id=created_by_id,
        )
        db.add(row); db.commit(); db.refresh(row)
        return row

    def create_connection(self, db: Session, ws: Workspace, *, connector_key: str, piece_name: str,
                          display_name: str, auth_type: str, fields: dict,
                          created_by_id) -> ConnectorConnection:
        from . import activepieces_client as ap, connector_provisioning as cp
        project_id = cp.get_or_create_ap_project(db, ws)
        external_id = f"ws_{ws.id.hex}__{connector_key}__{uuid.uuid4().hex[:8]}"
        created = ap.create_app_connection(
            project_id=project_id, piece_name=piece_name, display_name=display_name,
            external_id=external_id, auth_type=auth_type, fields=fields,
        )
        return self._record(db, ws, connector_key=connector_key, piece_name=piece_name,
                            display_name=display_name, created=created, external_id=external_id,
                            created_by_id=created_by_id)

    def create_oauth2_connection(self, db: Session, ws: Workspace, *, connector_key: str,
                                 piece_name: str, display_name: str, client_id: str, client_secret: str,
                                 code: str, redirect_url: str, scope: str,
                                 authorization_method: Optional[str] = None,
                                 code_verifier: Optional[str] = None, created_by_id=None) -> ConnectorConnection:
        from . import activepieces_client as ap, connector_provisioning as cp
        project_id = cp.get_or_create_ap_project(db, ws)
        external_id = f"ws_{ws.id.hex}__{connector_key}__{uuid.uuid4().hex[:8]}"
        created = ap.create_oauth2_connection(
            project_id=project_id, piece_name=piece_name, display_name=display_name,
            external_id=external_id, client_id=client_id, client_secret=client_secret, code=code,
            redirect_url=redirect_url, scope=scope, authorization_method=authorization_method,
            code_verifier=code_verifier,
        )
        return self._record(db, ws, connector_key=connector_key, piece_name=piece_name,
                            display_name=display_name, created=created, external_id=external_id,
                            created_by_id=created_by_id)

    def list_connections(self, db: Session, ws: Workspace) -> list[ConnectorConnection]:
        return (
            db.query(ConnectorConnection)
            .filter(ConnectorConnection.workspace_id == ws.id)
            .order_by(ConnectorConnection.created_at.desc())
            .all()
        )

    def delete_connection(self, db: Session, ws: Workspace, connection: ConnectorConnection) -> None:
        from . import activepieces_client as ap
        try:
            ap.delete_connection(connection.ce_connection_id)
        except ap.ActivepiecesError:
            pass  # best-effort on the engine side; always clean up our mapping row
        db.delete(connection); db.commit()

    def run_action(self, db: Session, ws: Workspace, connection: ConnectorConnection,
                   action_name: str, input: Optional[dict] = None) -> dict:
        from . import connector_provisioning as cp
        return cp.run_connection_action(db, ws, connection, action_name, input)

    def agent_tool_surface(self, db: Session, ws: Workspace) -> Optional[dict]:
        from . import connector_provisioning as cp
        return cp.workspace_connector_mcp(db, ws)

    @property
    def agent_allowed_tools(self) -> list[str]:
        from . import connector_provisioning as cp
        return cp.AGENT_ALLOWED_TOOLS


_REGISTRY: dict[str, ConnectorEngine] = {"activepieces": ActivepiecesEngine()}
DEFAULT_ENGINE = "activepieces"


def resolve_connector_engine(engine: Optional[str] = None) -> ConnectorEngine:
    """The engine for ``engine`` (falling back to the default). Route per-connection via
    ``resolve_connector_engine(connection.engine)``."""
    return _REGISTRY.get(engine or DEFAULT_ENGINE) or _REGISTRY[DEFAULT_ENGINE]
