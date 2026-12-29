"""Repo-scoped @mention autosuggest (atlas #150).

Mounted at /repos/{owner}/{repo}/mentions. Powers the @-autocomplete in comment boxes:
prefix-search the repo's workspace members (+ owner) so authors can pick who to notify.
The notify pipeline itself already exists (services.mentions.sync_mentions on save, #149/#154).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..services import repo_identifier as rid
from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository

router = APIRouter()


def _get_repo(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


@router.get("/suggest")
async def suggest_mentions(
    owner: str,
    repo: str,
    q: str = "",
    types: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unified @-typeahead over the artifacts THIS platform owns — people, issues, and docs — so an
    author references them inline without leaving the compose box (the thing Slack/Jira can't do
    natively). ``types`` (comma-separated: user,issue,doc) scopes the results — the `#` fast-path
    passes ``types=issue``; empty = all. Returns {users:[...] (back-compat), items:[{type,label,
    sublabel,insert,href}]}: `insert` is the exact text to drop at the caret (people → "@name ",
    issue/doc → a Markdown link that renders clickable). Empty q surfaces recent items. Capped per
    type."""
    from sqlalchemy import or_
    from ..services import mentions
    from ..models.issue import Issue
    from ..models.document import Document
    from .proposals import _accessible_repo_ids

    repository = _get_repo(owner, repo, db, current_user)
    requested = {t.strip() for t in (types or "").split(",") if t.strip()}
    def want(t: str) -> bool:
        return not requested or t in requested

    ql = (q or "").strip().lstrip("@#").strip()

    # Workspace-wide scope: reference issues/docs across ALL accessible repos in this repo's workspace
    # (cross-project referencing is the workspace-level value), falling back to just this repo when it
    # isn't in a workspace. Each result's link is built with ITS OWN repo's owner/name.
    repo_meta: dict = {}
    if repository.workspace_id:
        accessible = _accessible_repo_ids(db, current_user)
        rows = (db.query(Repository.id, Repository.name, User.username)
                .join(User, Repository.owner_id == User.id)
                .filter(Repository.workspace_id == repository.workspace_id).all())
        repo_meta = {rid: (uname, rname) for (rid, rname, uname) in rows if rid in accessible}
    repo_meta.setdefault(repository.id, (owner, repo))  # always include the current repo
    repo_ids = list(repo_meta.keys())
    multi = len(repo_ids) > 1

    def _base(rid) -> str:
        o, r = repo_meta.get(rid, (owner, repo))
        return f"/{o}/{r}"

    users = mentions.suggest_mentionable(db, repository, q=q) if want("user") else []
    items: list[dict] = [
        {"type": "user", "label": u["username"], "sublabel": u.get("user_type") or "member",
         "insert": f"@{u['username']} ", "href": None}
        for u in users
    ]

    if want("issue"):
        iq = db.query(Issue).filter(Issue.repository_id.in_(repo_ids))
        if ql:
            # Search title AND body — so "#refund" finds refund work even when the title doesn't
            # literally say "refund" (a common cause of a "blank" #-list).
            conds = [Issue.title.ilike(f"%{ql}%"), Issue.body.ilike(f"%{ql}%")]
            if ql.isdigit():
                conds.append(Issue.number == int(ql))
            iq = iq.filter(or_(*conds))
        for iss in iq.order_by(Issue.updated_at.desc()).limit(8).all():
            b = _base(iss.repository_id)
            st = iss.state.value if hasattr(iss.state, "value") else str(iss.state)
            rname = repo_meta.get(iss.repository_id, (owner, repo))[1]
            # The issue's ID (DP-9) and address (/demo-project/issue/DP-9); a project without an identifier keeps #9.
            key = iss.identifier
            href = rid.issue_path(iss) or f"{b}/issues/{iss.number}"
            items.append({
                "type": "issue", "label": f"{key} {iss.title}",
                "sublabel": f"{rname} · {st}" if multi else st,
                "insert": f"[{key} {iss.title}]({href}) ",
                "href": href,
            })

    if want("doc"):
        dq = db.query(Document).filter(Document.repository_id.in_(repo_ids))
        if ql:
            dq = dq.filter(Document.title.ilike(f"%{ql}%"))
        for d in dq.order_by(Document.updated_at.desc()).limit(8).all():
            b = _base(d.repository_id)
            title = d.title or "Untitled"
            rname = repo_meta.get(d.repository_id, (owner, repo))[1]
            items.append({
                "type": "doc", "label": title, "sublabel": rname if multi else "doc",
                "insert": f"[{title}]({b}/docs/{d.id}) ", "href": f"{b}/docs/{d.id}",
            })

    return {"users": users, "items": items}
