"""Unified spec capability resolver (atlas #568 — participation model P1).

ONE place answers "what can this principal do on this spec", folding the axes the rest of the
codebase enforces piecemeal:

  1. GRANT   — ``doc_access.effective_role``: 'editor' | 'viewer' | None (a repo member ⇒ editor).
  2. GOVERN  — the engineer gate (repo owner / owner|admin role / assigned reviewer) that guards the
               RELEASE actions (approve / request_changes / waive_ac …).
  3. CEILING — human vs agent: agents EXECUTE (edit / comment / mark-AC-met) but never RELEASE or
               MANAGE (approve / request_changes / share / delete / …), regardless of grant. This is
               the "accountability sits with humans" spine.

Plus readiness/lock STATE gates (can't edit a locked/approved spec; approve only from in_review).

The endpoints remain the authoritative hard stops (defense in depth). This resolver is the single
source the UI reads to render the right controls, and the check new code (and the #555 collab socket)
can call so all three agree on one answer.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..core import doc_access
from ..rbac.enforcer import get_user_roles
from ..core.actors import acts_as_agent

# ── capability vocabulary (grouped by tier) ─────────────────────────────────────────────────────
READ = {"view", "query", "comment"}
AUTHOR = {"edit", "add_ac", "mark_ac_met", "attach", "request_review", "review"}
GOVERN = {"approve", "request_changes", "waive_ac", "sign_off", "supersede", "deprecate",
          "force_unlock", "human_verify"}
MANAGE = {"manage_sharing", "delete", "retention"}
HUMAN_ONLY = GOVERN | MANAGE   # agents are barred from ALL of these, regardless of grant


def readiness_str(document) -> str:
    r = getattr(document, "readiness", None)
    return (r.value if hasattr(r, "value") else r) or "draft"


def _is_agent(user) -> bool:
    return acts_as_agent(user)


def capabilities_from(*, role, is_human: bool, readiness: str, locked: bool,
                      can_govern: bool, can_manage: bool) -> set:
    """The pure capability rule — scope-agnostic. Repo AND workspace callers resolve the inputs
    (grant role, whether the caller may govern/manage in that scope) their own way, then call this so
    the rule lives in ONE place. ``role`` is 'editor' | 'viewer' | None."""
    if role is None:
        return set()
    caps = set(READ)  # any access → read + discuss
    editable = readiness in ("draft", "needs_rework") and not locked
    if role == "editor":
        caps.add("review")
        if readiness == "draft":
            caps.add("request_review")
        if editable:
            caps.update({"edit", "add_ac", "mark_ac_met", "attach"})
    # Release/assign + manage: HUMAN-ONLY, further gated by govern / manage.
    if is_human and role == "editor":
        if can_govern:
            caps.add("waive_ac")
            if readiness == "in_review":
                caps.update({"approve", "request_changes"})
            if readiness == "agent_ready":
                caps.add("force_unlock")
            caps.update({"sign_off", "supersede", "deprecate", "human_verify"})
        if can_manage:
            caps.update(MANAGE)
    return caps


def is_owner_admin(owner: str, repository, user) -> bool:
    """Repo owner or an owner/admin role on the repo — the 'manage' (share/delete/retention) gate."""
    if getattr(repository, "owner_id", None) == user.id:
        return True
    try:
        return any(r in ("owner", "admin") for r in get_user_roles(user.username, owner))
    except Exception:  # noqa: BLE001 - role lookup is best-effort; deny on failure
        return False


def is_engineer(db: Session, repository, document, owner: str, user) -> bool:
    """Mirror of documents._require_engineer (without raising): repo owner, an owner/admin role on
    the repo, OR the assigned pending reviewer on this document — the 'govern' (approve/request) gate."""
    if is_owner_admin(owner, repository, user):
        return True
    from ..models.document import DocumentReview, ReviewStatus
    pending = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.document_id == document.id,
            DocumentReview.reviewer_id == user.id,
            DocumentReview.status == ReviewStatus.PENDING,
        )
        .first()
    )
    return bool(pending)


def capabilities_for(db: Session, repository, document, owner: str, user) -> set:
    """REPO-scoped: the set of capabilities this principal has on this spec right now. Resolves the
    grant via ``doc_access.effective_role`` and govern/manage via the engineer / owner-admin gates,
    then defers to ``capabilities_from`` (the shared rule). Workspace docs use their own resolver."""
    role = doc_access.effective_role(db, repository, document, user)  # 'editor' | 'viewer' | None
    if role is None:
        return set()
    return capabilities_from(
        role=role,
        is_human=not _is_agent(user),
        readiness=readiness_str(document),
        locked=bool(getattr(document, "is_locked", False)),
        can_govern=is_engineer(db, repository, document, owner, user),
        can_manage=is_owner_admin(owner, repository, user),
    )


def can(db: Session, repository, document, owner: str, user, action: str) -> bool:
    """True iff the principal may perform ``action`` on the spec right now."""
    return action in capabilities_for(db, repository, document, owner, user)
