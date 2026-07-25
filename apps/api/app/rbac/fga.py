"""OpenFGA (ReBAC) client for the documents/folders authorization graph.

This is the "Confluence for agents" permission layer. It owns the resource
HIERARCHY (workspace → repository → folder → document), per-object/-folder
SHARING (additive — a share only ever widens access), and the human-vs-agent
release gate. Coarse workspace RBAC (the read/create/update/delete matrix) stays
in Casbin (``app/rbac/enforcer.py``).

Everything is gated behind ``settings.RBAC_FGA_ENABLED``. While off, ``enabled()``
returns False and callers keep using the Casbin path — the mutation helpers below
become no-ops so you can deploy this module before provisioning a store. Provision
with ``scripts/fga_bootstrap.py`` then backfill with ``scripts/fga_backfill.py``.

Model source of truth: ``app/rbac/model.fga``. Relation names here MUST match it.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Iterable, Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

# Relationship-condition name from model.fga (the human-vs-agent gate).
_HUMAN_CONDITION = "actor_is_human"

_client = None  # openfga_sdk.sync.OpenFgaClient — lazy singleton
_lock = threading.Lock()


# ── Tuple-key builders ───────────────────────────────────────────────────────
# FGA keys: users by USERNAME (matches the Casbin subject), objects by UUID string,
# workspaces by SLUG (matches the Casbin domain). Keep these the single source of
# how an app entity maps to an FGA identifier.

def user_ref(username: str) -> str:
    return f"user:{username}"


def group_member(name: str) -> str:
    """A group userset used as the *user* side of a grant (group:<name>#member)."""
    return f"group:{name}#member"


def group_ref(team_id) -> str:
    """The group OBJECT key (group:<team_id>) — the target of a member tuple."""
    return f"group:{team_id}"


def ws(slug: str) -> str:
    return f"workspace:{slug}"


def repo(repo_id) -> str:
    return f"repository:{repo_id}"


def folder(folder_id) -> str:
    return f"folder:{folder_id}"


def doc(doc_id) -> str:
    return f"document:{doc_id}"


def agent(agent_username: str) -> str:
    return f"agent:{agent_username}"


PUBLIC = "user:*"  # anonymous/everyone grant (only valid on shared_viewer)


@dataclass(frozen=True)
class Tuple:
    """A relationship tuple. ``condition`` names a model.fga condition (e.g. the
    humanness gate on workspace#human); leave it None for plain tuples."""

    user: str
    relation: str
    object: str
    condition: Optional[str] = None


def enabled() -> bool:
    """True only when FGA is switched on AND a store is configured."""
    return bool(settings.RBAC_FGA_ENABLED and settings.FGA_STORE_ID)


def get_client():
    """Lazy, thread-safe singleton sync client. Raises if FGA isn't configured."""
    global _client
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        if not settings.FGA_STORE_ID:
            raise RuntimeError("FGA_STORE_ID is not set — run scripts/fga_bootstrap.py first")

        from openfga_sdk import ClientConfiguration
        from openfga_sdk.sync import OpenFgaClient

        kwargs = dict(
            api_url=settings.FGA_API_URL,
            store_id=settings.FGA_STORE_ID,
            authorization_model_id=settings.FGA_AUTHORIZATION_MODEL_ID,
        )
        if settings.FGA_API_TOKEN:
            from openfga_sdk.credentials import CredentialConfiguration, Credentials

            kwargs["credentials"] = Credentials(
                method="api_token",
                configuration=CredentialConfiguration(api_token=settings.FGA_API_TOKEN),
            )
        _client = OpenFgaClient(ClientConfiguration(**kwargs))
        return _client


def close() -> None:
    """Release the client (call on app shutdown)."""
    global _client
    with _lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:
                logger.debug("FGA client close failed", exc_info=True)
            _client = None


# ── Decisions ────────────────────────────────────────────────────────────────

def check(user: str, relation: str, object: str, *, actor_type: Optional[str] = None) -> bool:
    """Does ``user`` have ``relation`` on ``object``? ``actor_type`` ("human"/"agent")
    is passed as context for the humanness gate — required for can_release/human checks.

    Fail-CLOSED: any FGA error returns False (deny). The caller decides whether to
    fall back to Casbin; a bare check must never fail open."""
    try:
        from openfga_sdk.client.models import ClientCheckRequest

        body = ClientCheckRequest(
            user=user,
            relation=relation,
            object=object,
            context=({"actor_type": actor_type} if actor_type is not None else None),
        )
        resp = get_client().check(body)
        return bool(getattr(resp, "allowed", False))
    except Exception:
        logger.warning("FGA check failed (%s#%s@%s) — denying", object, relation, user, exc_info=True)
        return False


def list_objects(
    user: str, relation: str, type: str, *, actor_type: Optional[str] = None
) -> list[str]:
    """Every object id of ``type`` on which ``user`` has ``relation`` (the reverse
    index for list views, e.g. all documents a user can view). Returns bare ids
    (``document:123`` → ``123``). Fail-CLOSED to an empty list."""
    try:
        from openfga_sdk.client.models import ClientListObjectsRequest

        body = ClientListObjectsRequest(
            user=user,
            relation=relation,
            type=type,
            context=({"actor_type": actor_type} if actor_type is not None else None),
        )
        resp = get_client().list_objects(body)
        prefix = f"{type}:"
        return [o[len(prefix):] if o.startswith(prefix) else o for o in (resp.objects or [])]
    except Exception:
        logger.warning("FGA list_objects failed (%s#%s@%s)", type, relation, user, exc_info=True)
        return []


def _resolve_agent_owner(agent_username: str) -> Optional[str]:
    """Username of the agent's creating user (its authority ceiling), read from the
    agent#owner tuple. None if unknown/unresolvable."""
    try:
        from openfga_sdk import ReadRequestTupleKey

        resp = get_client().read(ReadRequestTupleKey(relation="owner", object=agent(agent_username)))
        for t in (getattr(resp, "tuples", None) or []):
            u = t.key.user
            if u and u.startswith("user:"):
                return u[len("user:"):]
    except Exception:
        logger.warning("FGA agent-owner resolve failed for %s", agent_username, exc_info=True)
    return None


def list_object_grants(object_ref: str) -> list:
    """Read the shared_viewer/shared_editor grants on an object (document:/folder:). Returns
    [{"user": <subject>, "role": "viewer"|"editor"}] — subjects like ``user:*`` (public),
    ``group:<id>#member`` (team), or ``user:<name>``. Best-effort; [] when off / on error.
    Used to surface FGA-only grants (public/team) that have no DB share row."""
    if not enabled():
        return []
    out = []
    try:
        from openfga_sdk import ReadRequestTupleKey

        client = get_client()
        for rel, role in (("shared_viewer", "viewer"), ("shared_editor", "editor"),
                          ("shared_workspace", "workspace")):
            resp = client.read(ReadRequestTupleKey(relation=rel, object=object_ref))
            for t in (getattr(resp, "tuples", None) or []):
                out.append({"user": t.key.user, "role": role})
    except Exception:
        logger.warning("FGA list_object_grants failed for %s", object_ref, exc_info=True)
    return out


def list_workspace_doc_grants(slug: str) -> list:
    """Read the explicit docs_viewer/docs_editor doc-space grants on a workspace (atlas #421).
    Returns [{"user": <subject>, "role": "viewer"|"editor"}] — subjects like ``user:<name>`` or
    ``group:<id>#member`` (team). Computed grants (owner/admin via full_access) are NOT stored as
    tuples, so this lists only the grants an admin explicitly made. [] when off / on error."""
    if not enabled():
        return []
    out = []
    try:
        from openfga_sdk import ReadRequestTupleKey

        client = get_client()
        for rel, role in (("docs_viewer", "viewer"), ("docs_editor", "editor")):
            resp = client.read(ReadRequestTupleKey(relation=rel, object=ws(slug)))
            for t in (getattr(resp, "tuples", None) or []):
                out.append({"user": t.key.user, "role": role})
    except Exception:
        logger.warning("FGA list_workspace_doc_grants failed for %s", slug, exc_info=True)
    return out


def check_as_agent(
    agent_username: str, relation: str, object: str, *, owner_username: Optional[str] = None
) -> bool:
    """Ceiling check for an agent principal: allowed ONLY IF the agent's CREATING USER is
    allowed. Guarantees agent authority <= creator authority (atlas #392) by evaluating the
    creator's own access — the agent can never exceed it, and the same holds for any tool the
    agent drives through this one decision point.

    Fail-CLOSED: an agent with no resolvable creator has no authority. ``owner_username``
    short-circuits the creator lookup when the caller already knows it (User.created_by_id)."""
    owner = owner_username or _resolve_agent_owner(agent_username)
    if not owner:
        return False
    return check(user_ref(owner), relation, object)


# ── Writes ───────────────────────────────────────────────────────────────────

def write(writes: Iterable[Tuple] = (), deletes: Iterable[Tuple] = (), *,
          mirror: bool = False, desc: str = "") -> None:
    """Apply tuple writes/deletes. No-op when FGA is disabled so mutation call sites
    can dual-write unconditionally. Deletes ignore the condition field.

    ``mirror=True`` marks this as a best-effort MIRROR of a DB write (Casbin/DB is the
    source of truth). On failure it LOGS A WARNING and swallows — so the primary DB
    operation isn't broken, but the resulting drift is VISIBLE (never silent). Drift is
    then self-healed by ``scripts/fga_backfill.py --prune``. Without mirror, failures
    raise (for FGA-only primary writes like public/team shares, which have no DB backing)."""
    if not enabled():
        return
    writes, deletes = list(writes), list(deletes)
    if not writes and not deletes:
        return
    from openfga_sdk.client.models import ClientTuple, ClientWriteRequest

    def _to_client(t: Tuple, with_condition: bool):
        kwargs = dict(user=t.user, relation=t.relation, object=t.object)
        if with_condition and t.condition:
            from openfga_sdk import RelationshipCondition

            kwargs["condition"] = RelationshipCondition(name=t.condition)
        return ClientTuple(**kwargs)

    body = ClientWriteRequest(
        writes=[_to_client(t, True) for t in writes] or None,
        deletes=[_to_client(t, False) for t in deletes] or None,
    )
    try:
        get_client().write(body)
    except Exception:
        if not mirror:
            raise
        logger.warning(
            "FGA mirror write FAILED (%s) — DB/FGA drift, run fga_backfill.py --prune. "
            "writes=%s deletes=%s",
            desc or "?",
            [(t.user, t.relation, t.object) for t in writes],
            [(t.user, t.relation, t.object) for t in deletes],
            exc_info=True,
        )


# ── High-level dual-write helpers (call from the matching mutation endpoints) ──
# These build the right tuples so route handlers never hand-craft FGA keys.

def grant_workspace_role(username: str, role: str, slug: str) -> None:
    write(writes=[Tuple(user_ref(username), role, ws(slug))],
          mirror=True, desc=f"grant {role} {username}@{slug}")


def revoke_workspace_role(username: str, role: str, slug: str) -> None:
    write(deletes=[Tuple(user_ref(username), role, ws(slug))],
          mirror=True, desc=f"revoke {role} {username}@{slug}")


def grant_repo_member(username: str, repo_id) -> None:
    write(writes=[Tuple(user_ref(username), "confined_member", repo(repo_id))],
          mirror=True, desc=f"grant repo-member {username}@{repo_id}")


def revoke_repo_member(username: str, repo_id) -> None:
    write(deletes=[Tuple(user_ref(username), "confined_member", repo(repo_id))],
          mirror=True, desc=f"revoke repo-member {username}@{repo_id}")


def set_repo_placement(repo_id, owner_username: str, slug: Optional[str] = None) -> None:
    """Owner tuple always; workspace tuple only when the repo is in a workspace."""
    writes = [Tuple(user_ref(owner_username), "owner", repo(repo_id))]
    if slug:
        writes.append(Tuple(ws(slug), "workspace", repo(repo_id)))
    write(writes=writes, mirror=True, desc=f"repo placement {repo_id}")


def set_folder_placement(folder_id, repo_id, parent_id=None) -> None:
    writes = [Tuple(repo(repo_id), "repository", folder(folder_id))]
    if parent_id is not None:
        writes.append(Tuple(folder(parent_id), "parent", folder(folder_id)))
    write(writes=writes, mirror=True, desc=f"folder placement {folder_id}")


def set_document_placement(doc_id, author_username: str, folder_id=None, repo_id=None) -> None:
    writes = [Tuple(user_ref(author_username), "author", doc(doc_id))]
    if folder_id is not None:
        writes.append(Tuple(folder(folder_id), "folder", doc(doc_id)))
    elif repo_id is not None:
        writes.append(Tuple(repo(repo_id), "repository", doc(doc_id)))
    write(writes=writes, mirror=True, desc=f"doc placement {doc_id}")


def _share_grantee(username: Optional[str] = None, group: Optional[str] = None, public: bool = False) -> str:
    if public:
        return PUBLIC
    if group is not None:
        return group_member(group)
    if username is not None:
        return user_ref(username)
    raise ValueError("share grantee requires username, group, or public=True")


def share_document(doc_id, role: str, *, username=None, group=None, public=False, mirror=False) -> None:
    """role ∈ {viewer, editor}. public/group only valid for viewer per the model.
    mirror=True for the per-user dual-write (DB-backed → log on failure); default raises
    (public/team grants are FGA-only, so callers surface the error)."""
    write(writes=[Tuple(_share_grantee(username, group, public), f"shared_{role}", doc(doc_id))],
          mirror=mirror, desc=f"share doc {doc_id} {role}")


def unshare_document(doc_id, role: str, *, username=None, group=None, public=False, mirror=False) -> None:
    write(deletes=[Tuple(_share_grantee(username, group, public), f"shared_{role}", doc(doc_id))],
          mirror=mirror, desc=f"unshare doc {doc_id} {role}")


def share_folder(folder_id, role: str, *, username=None, group=None, public=False, mirror=False) -> None:
    write(writes=[Tuple(_share_grantee(username, group, public), f"shared_{role}", folder(folder_id))],
          mirror=mirror, desc=f"share folder {folder_id} {role}")


def unshare_folder(folder_id, role: str, *, username=None, group=None, public=False, mirror=False) -> None:
    write(deletes=[Tuple(_share_grantee(username, group, public), f"shared_{role}", folder(folder_id))],
          mirror=mirror, desc=f"unshare folder {folder_id} {role}")


def share_document_workspace(doc_id, slug: str) -> None:
    """Workspace-scoped public: everyone in <slug> can view this doc (never cross-tenant)."""
    write(writes=[Tuple(ws(slug), "shared_workspace", doc(doc_id))])


def unshare_document_workspace(doc_id, slug: str) -> None:
    write(deletes=[Tuple(ws(slug), "shared_workspace", doc(doc_id))])


def share_folder_workspace(folder_id, slug: str) -> None:
    write(writes=[Tuple(ws(slug), "shared_workspace", folder(folder_id))])


def unshare_folder_workspace(folder_id, slug: str) -> None:
    write(deletes=[Tuple(ws(slug), "shared_workspace", folder(folder_id))])


def grant_workspace_docs(slug: str, relation: str, *, username=None, team_id=None) -> None:
    """Workspace doc-space grant (atlas #421). relation = 'docs_viewer' | 'docs_editor';
    grantee is a user OR a team → access across ALL docs/folders in the workspace."""
    subject = group_member(str(team_id)) if team_id else user_ref(username)
    write(writes=[Tuple(subject, relation, ws(slug))], mirror=True, desc=f"grant {relation} {slug}")


def revoke_workspace_docs(slug: str, relation: str, *, username=None, team_id=None) -> None:
    subject = group_member(str(team_id)) if team_id else user_ref(username)
    write(deletes=[Tuple(subject, relation, ws(slug))], mirror=True, desc=f"revoke {relation} {slug}")


def set_document_workspace(doc_id, slug: str) -> None:
    """Home a document in a workspace (project-independent). document:<id>#workspace@workspace:<slug>."""
    write(writes=[Tuple(ws(slug), "workspace", doc(doc_id))], mirror=True, desc=f"doc workspace {doc_id}")


def set_folder_workspace(folder_id, slug: str, parent_id=None) -> None:
    """Home a folder in a workspace (project-independent). Also writes the parent edge when
    the folder is nested, so a workspace-level folder tree cascades shares like a repo tree."""
    writes = [Tuple(ws(slug), "workspace", folder(folder_id))]
    if parent_id is not None:
        writes.append(Tuple(folder(parent_id), "parent", folder(folder_id)))
    write(writes=writes, mirror=True, desc=f"folder workspace {folder_id}")


def seed_workspace_human(slug: str) -> None:
    """Write the humanness-gate wildcard tuple for a workspace (idempotent to intent)."""
    write(writes=[Tuple(PUBLIC, "human", ws(slug), condition=_HUMAN_CONDITION)],
          mirror=True, desc=f"seed human {slug}")


def set_agent_owner(agent_username: str, owner_username: str) -> None:
    """Record the agent→creator edge — the authority-ceiling link used by check_as_agent."""
    write(writes=[Tuple(user_ref(owner_username), "owner", agent(agent_username))],
          mirror=True, desc=f"agent owner {agent_username}")


def grant_group_member(team_id, username: str) -> None:
    """Add a user to a team/group: group:<team_id>#member@user:<username>."""
    write(writes=[Tuple(user_ref(username), "member", group_ref(team_id))],
          mirror=True, desc=f"grant team-member {username}@{team_id}")


def revoke_group_member(team_id, username: str) -> None:
    write(deletes=[Tuple(user_ref(username), "member", group_ref(team_id))],
          mirror=True, desc=f"revoke team-member {username}@{team_id}")
