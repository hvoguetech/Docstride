"""Repo-scoped @mention autosuggest (atlas #150).

Mounted at /repos/{owner}/{repo}/mentions. Powers the @-autocomplete in comment boxes:
prefix-search the repo's workspace members (+ owner) so authors can pick who to notify.
The notify pipeline itself already exists (services.mentions.sync_mentions on save, #149/#154).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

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

    repository = _get_repo(owner, repo, db, current_user)
    requested = {t.strip() for t in (types or "").split(",") if t.strip()}
    def want(t: str) -> bool:
        return not requested or t in requested

    ql = (q or "").strip().lstrip("@#").strip()
    base = f"/{owner}/{repo}"

    users = mentions.suggest_mentionable(db, repository, q=q) if want("user") else []
    items: list[dict] = [
        {"type": "user", "label": u["username"], "sublabel": u.get("user_type") or "member",
         "insert": f"@{u['username']} ", "href": None}
        for u in users
    ]

    if want("issue"):
        iq = db.query(Issue).filter(Issue.repository_id == repository.id)
        if ql:
            # Search title AND body — so "#refund" finds refund work even when the title doesn't
            # literally say "refund" (a common cause of a "blank" #-list).
            conds = [Issue.title.ilike(f"%{ql}%"), Issue.body.ilike(f"%{ql}%")]
            if ql.isdigit():
                conds.append(Issue.number == int(ql))
            iq = iq.filter(or_(*conds))
        for iss in iq.order_by(Issue.number.desc()).limit(5).all():
            st = iss.state.value if hasattr(iss.state, "value") else str(iss.state)
            items.append({
                "type": "issue", "label": f"#{iss.number} {iss.title}", "sublabel": st,
                "insert": f"[#{iss.number} {iss.title}]({base}/issues/{iss.number}) ",
                "href": f"{base}/issues/{iss.number}",
            })

    if want("doc"):
        dq = db.query(Document).filter(Document.repository_id == repository.id)
        if ql:
            dq = dq.filter(Document.title.ilike(f"%{ql}%"))
        for d in dq.order_by(Document.updated_at.desc()).limit(5).all():
            title = d.title or "Untitled"
            items.append({
                "type": "doc", "label": title, "sublabel": "doc",
                "insert": f"[{title}]({base}/docs/{d.id}) ", "href": f"{base}/docs/{d.id}",
            })

    return {"users": users, "items": items}
