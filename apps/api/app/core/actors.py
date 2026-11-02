"""Who is acting: a person, or an agent/script.

Human-only (accountability) actions — approve, waive, supersede, protected labels, ship, decide —
must be done by a person signed in to Atlas. Two kinds of principal count as an agent for those
gates:

* an agent account (``user_type == "agent"``), and
* ANY request authenticated with an API key (``gpc_``), even one minted on a human's own account.
  Otherwise an agent configured with a person's key would pass every human-only gate.

``middleware.auth`` marks key-authenticated principals with ``_via_api_key``. Always use these
helpers for human-only checks — a guard test rejects raw ``user_type == "agent"`` comparisons
elsewhere.
"""

from fastapi import HTTPException, status

VIA_API_KEY_ATTR = "_via_api_key"


def mark_via_api_key(user) -> None:
    """Flag this request's principal as authenticated by an API key (request-scoped instance)."""
    setattr(user, VIA_API_KEY_ATTR, True)


def via_api_key(user) -> bool:
    return bool(getattr(user, VIA_API_KEY_ATTR, False))


def agent_account_clause(user_model):
    """SQL filter for agent ACCOUNTS (listing / display — e.g. "which revisions did agents write").
    Not an accountability gate: use acts_as_agent / require_human for those."""
    return user_model.user_type == "agent"


def is_agent_account(user) -> bool:
    """The ACCOUNT is an agent user — for display/listing, not for accountability gates."""
    return getattr(user, "user_type", "human") == "agent"


def acts_as_agent(user) -> bool:
    """True when this principal may NOT perform human-only actions: an agent account, or any
    request made with an API key."""
    return is_agent_account(user) or via_api_key(user)


def require_human(user, detail: str = "Only a person can do this") -> None:
    """403 unless a person signed in to Atlas (not an agent, not an API key) is acting."""
    if acts_as_agent(user):
        if via_api_key(user) and not is_agent_account(user):
            detail = f"{detail} — API keys can't do it; sign in to Atlas to continue"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
