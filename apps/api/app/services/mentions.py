"""@mention parsing, resolution, and sync (atlas #149) + inbox helpers (#154).

- ``extract_mention_handles`` pulls ``@username`` tokens from free text.
- ``resolve_mentioned_users`` maps handles to real users, scoped to the repo's
  workspace membership when that's resolvable (falls back to any existing user so
  the parser still works in environments without the RBAC enforcer, e.g. tests).
- ``sync_mentions`` idempotently reconciles the ``mentions`` rows for a source
  (comment / body): adds new mentions, drops removed ones, preserves read-state.
- Inbox helpers (``inbox_items`` / ``unread_count`` / ``mark_read`` / ``mark_all_read``)
  back the per-user mention inbox.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ..models.mention import Mention, MENTION_SOURCE_TYPES
from ..models.user import User
from ..models.repository import Repository

logger = logging.getLogger(__name__)

# @handle: preceded by start/whitespace/punct (NOT a word char or '@', so emails like
# a@b.com don't match); handle starts alphanumeric, then [A-Za-z0-9._-], max 39 chars.
_MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9][A-Za-z0-9._-]{0,38})")


def extract_mention_handles(text: Optional[str]) -> set[str]:
    """Return the distinct ``@handle`` usernames in ``text`` (without the ``@``).

    Trailing dots are trimmed (so "ping @bob." yields "bob")."""
    if not text:
        return set()
    return {m.group(1).rstrip(".") for m in _MENTION_RE.finditer(text)}


def resolve_mentioned_users(
    db: Session,
    text: Optional[str],
    repository: Optional[Repository] = None,
    exclude_user_id=None,
) -> list[User]:
    """Resolve ``@handles`` in text to real users. Self-mentions (``exclude_user_id``)
    are dropped.

    v1 resolves any existing user by exact username; the autosuggest UI (#150) only
    offers workspace members, so in practice handles are members. Tightening the write
    path to a hard workspace-membership gate is a follow-up (membership currently lives
    in the RBAC enforcer, which isn't cheaply queryable here)."""
    handles = extract_mention_handles(text)
    if not handles:
        return []
    users = db.query(User).filter(User.username.in_(handles)).all()
    return [u for u in users if u.id != exclude_user_id]


def suggest_mentionable(db: Session, repository: Repository, q: str = "",
                        limit: int = 8) -> list[dict]:
    """Prefix-search people mentionable in this repo — the @autosuggest source (#150).

    The mentionable set is the repo's workspace members (the "organisation") plus the repo
    owner. ``q`` (with or without a leading ``@``) filters by username prefix, case-insensitive.
    Returns [{username, avatar_url, user_type}] sorted by username, capped at ``limit``. Repos
    with no workspace fall back to just the owner. Best-effort — never raises."""
    from ..models.workspace import Workspace

    usernames: set[str] = set()
    owner = db.query(User).filter(User.id == repository.owner_id).first()
    if owner is not None:
        usernames.add(owner.username)

    if getattr(repository, "workspace_id", None):
        try:
            from ..rbac.enforcer import get_workspace_members
            ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            if ws is not None:
                for m in get_workspace_members(ws.slug):
                    if m.get("username"):
                        usernames.add(m["username"])
        except Exception as e:  # pragma: no cover — RBAC lookup is best-effort
            logger.debug("mentionable member lookup skipped: %s", e)

    if not usernames:
        return []

    prefix = (q or "").lstrip("@").lower()
    users = db.query(User).filter(User.username.in_(usernames)).all()
    out = [
        {"username": u.username, "avatar_url": getattr(u, "avatar_url", None),
         "user_type": getattr(u, "user_type", None)}
        for u in users
        if not prefix or u.username.lower().startswith(prefix)
    ]
    out.sort(key=lambda x: x["username"].lower())
    return out[:limit]


def sync_mentions(
    db: Session,
    *,
    source_type: str,
    source_id,
    text: Optional[str],
    author_id,
    repository: Repository,
) -> list:
    """Reconcile the ``mentions`` rows for one source to match ``text``.

    Idempotent: adds newly-mentioned users, deletes ones no longer present, leaves
    surviving rows (and their read-state) untouched. Flushes but does NOT commit —
    the caller owns the transaction. Returns the ids of the NEWLY-created mention rows
    (so the caller can notify them after commit)."""
    if source_type not in MENTION_SOURCE_TYPES:
        raise ValueError(f"unknown mention source_type: {source_type}")

    desired = {u.id for u in resolve_mentioned_users(db, text, repository, exclude_user_id=author_id)}

    existing = (
        db.query(Mention)
        .filter(Mention.source_type == source_type, Mention.source_id == source_id)
        .all()
    )
    existing_ids = {m.mentioned_user_id for m in existing}

    for m in existing:
        if m.mentioned_user_id not in desired:
            db.delete(m)

    ws_id = getattr(repository, "workspace_id", None)
    new_mentions = []
    for uid in desired - existing_ids:
        m = Mention(
            source_type=source_type,
            source_id=source_id,
            repository_id=repository.id,
            workspace_id=ws_id,
            mentioned_user_id=uid,
            author_id=author_id,
        )
        db.add(m)
        new_mentions.append(m)
    db.flush()
    # People @mentioned in an issue's description or comment are subscribed to the issue.
    from . import issue_subscribers
    issue_subscribers.on_mentions(db, source_type, source_id, [m.mentioned_user_id for m in new_mentions])
    return [m.id for m in new_mentions]


def create_ask_mentions(db: Session, *, source_id, workspace_id, author_id, user_ids) -> list:
    """File ``chat_ask`` inbox notifications for the "Ask" CTA on a chat conversation.

    Programmatic (not text-parsed), like ``doc_share``: one ``Mention`` row per recipient,
    the author excluded, deduped against the ``(source_type, source_id, user)`` uniqueness.
    ``source_id`` is the ask message id so each Ask is its own source (repeated Asks re-notify).
    Flushes but does NOT commit — the caller owns the transaction. Returns the NEW row ids
    (so the caller can Slack-DM them after commit via ``notify_new_mentions``)."""
    desired = {uid for uid in (user_ids or []) if uid and uid != author_id}
    if not desired:
        return []
    existing = {
        m.mentioned_user_id
        for m in db.query(Mention)
        .filter(Mention.source_type == "chat_ask", Mention.source_id == source_id)
        .all()
    }
    new_mentions = []
    for uid in desired - existing:
        m = Mention(
            source_type="chat_ask",
            source_id=source_id,
            repository_id=None,
            workspace_id=workspace_id,
            mentioned_user_id=uid,
            author_id=author_id,
        )
        db.add(m)
        new_mentions.append(m)
    db.flush()
    return [m.id for m in new_mentions]


def notify_new_mentions(new_ids) -> None:
    """Post-commit, best-effort Slack DM for each newly-created mention id. Safe to call with []."""
    for mid in new_ids or []:
        _schedule_slack_dm(mid)


def sync_mentions_safe(db: Session, **kwargs) -> None:
    """Best-effort ``sync_mentions`` for call sites where the primary write is already
    committed — a mention failure must never break commenting/editing. On error, roll
    back only the (uncommitted) mention work and log. After commit, ping each newly-
    mentioned person on Slack (best-effort) so "@Raj, do we still require B?" reaches
    them where they work, not just the in-app inbox."""
    new_ids: list = []
    try:
        new_ids = sync_mentions(db, **kwargs)
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("mention sync failed for %s", kwargs.get("source_type"), exc_info=True)
        return
    for mid in new_ids:
        _schedule_slack_dm(mid)


def sync_workspace_mentions(db: Session, *, source_type: str, source_id, text: Optional[str],
                            author_id, workspace_id) -> list:
    """Repo-less twin of ``sync_mentions`` for workspace-scoped sources (e.g. comments on a
    workspace/repo-less spec). Same reconcile semantics; the ``Mention`` rows carry ``workspace_id``
    and no ``repository_id``. Resolution is by @handle (``resolve_mentioned_users`` is repo-agnostic).
    Flushes but does NOT commit — the caller owns the transaction."""
    if source_type not in MENTION_SOURCE_TYPES:
        raise ValueError(f"unknown mention source_type: {source_type}")
    desired = {u.id for u in resolve_mentioned_users(db, text, None, exclude_user_id=author_id)}
    existing = (
        db.query(Mention)
        .filter(Mention.source_type == source_type, Mention.source_id == source_id)
        .all()
    )
    existing_ids = {m.mentioned_user_id for m in existing}
    for m in existing:
        if m.mentioned_user_id not in desired:
            db.delete(m)
    new_mentions = []
    for uid in desired - existing_ids:
        m = Mention(
            source_type=source_type,
            source_id=source_id,
            repository_id=None,
            workspace_id=workspace_id,
            mentioned_user_id=uid,
            author_id=author_id,
        )
        db.add(m)
        new_mentions.append(m)
    db.flush()
    return [m.id for m in new_mentions]


def sync_workspace_mentions_safe(db: Session, **kwargs) -> None:
    """Best-effort ``sync_workspace_mentions`` for call sites whose primary write already committed —
    a mention failure must never break commenting. Slack-DMs each newly-mentioned person post-commit."""
    new_ids: list = []
    try:
        new_ids = sync_workspace_mentions(db, **kwargs)
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("workspace mention sync failed for %s", kwargs.get("source_type"), exc_info=True)
        return
    for mid in new_ids:
        _schedule_slack_dm(mid)


def _schedule_slack_dm(mention_id) -> None:
    """Fire-and-forget Slack DM for a newly-created mention, off the request path (own session).
    Gated by MENTION_SLACK_NOTIFY; never raises. Skipped under pytest — a background thread opening
    its own session would fight the transactional test harness (delivery logic is tested directly)."""
    import os
    from ..core.config import settings
    if not getattr(settings, "MENTION_SLACK_NOTIFY", True) or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        import threading
        threading.Thread(target=notify_mention_slack, args=(mention_id,), daemon=True).start()
    except Exception:  # pragma: no cover - scheduling is best-effort
        logger.debug("could not schedule slack DM for mention %s", mention_id, exc_info=True)


def notify_mention_slack(mention_id, db: Optional[Session] = None) -> None:
    """DM the @mentioned user on Slack (runs post-commit). Fail-open: no Slack install for the
    workspace / the user isn't on that Slack (email lookup miss) / any error → silently skip; the
    in-app inbox mention still stands. The Slack id is resolved from the user's email. Opens its own
    session unless ``db`` is provided (the background path passes none; tests can pass the test db)."""
    from ..core.database import SessionLocal
    from ..core.config import settings
    from . import slack_install
    from .connectors import slack_api

    own = db is None
    if own:
        db = SessionLocal()
    try:
        mention = db.query(Mention).filter(Mention.id == mention_id).first()
        if mention is None:
            return
        ws_id = mention.workspace_id
        if ws_id is None and mention.repository_id:
            repo = db.query(Repository).filter(Repository.id == mention.repository_id).first()
            ws_id = repo.workspace_id if repo else None
        if ws_id is None:
            return
        bot = slack_install.bot_token_for_workspace(db, ws_id)
        if not bot:
            return
        user = db.query(User).filter(User.id == mention.mentioned_user_id).first()
        email = getattr(user, "email", None)
        if not email:
            return
        slack_uid = slack_api.lookup_user_by_email(bot, email)
        if not slack_uid:
            return
        ctx = resolve_context(db, mention)
        author = ctx.get("author_username") or "Someone"
        title = ctx.get("title") or "mentioned you"
        preview = ctx.get("preview")
        link = ctx.get("link")
        base = (settings.FRONTEND_BASE_URL or "").rstrip("/")
        url = f"{base}{link}" if link else f"{base}/inbox"
        text = f"*@{author}* {title}"
        if preview:
            text += f"\n> {preview}"
        text += f"\n{url}"
        slack_api.post_message(bot, slack_uid, text)
    except Exception:  # pragma: no cover - delivery is best-effort
        logger.debug("slack mention DM failed for %s", mention_id, exc_info=True)
    finally:
        if own:
            db.close()


# ── Inbox ───────────────────────────────────────────────────────────────────

def inbox_items(db: Session, user_id, *, unread_only: bool = False, limit: int = 50, offset: int = 0):
    q = db.query(Mention).filter(Mention.mentioned_user_id == user_id)
    if unread_only:
        q = q.filter(Mention.is_read.is_(False))
    return q.order_by(Mention.created_at.desc()).offset(offset).limit(limit).all()


def unread_count(db: Session, user_id) -> int:
    return (
        db.query(Mention)
        .filter(Mention.mentioned_user_id == user_id, Mention.is_read.is_(False))
        .count()
    )


def mark_read(db: Session, user_id, mention_id) -> Optional[Mention]:
    m = (
        db.query(Mention)
        .filter(Mention.id == mention_id, Mention.mentioned_user_id == user_id)
        .first()
    )
    if m is None:
        return None
    if not m.is_read:
        m.is_read = True
        m.read_at = datetime.now(timezone.utc)
        db.commit()
    return m


def mark_all_read(db: Session, user_id) -> int:
    now = datetime.now(timezone.utc)
    n = (
        db.query(Mention)
        .filter(Mention.mentioned_user_id == user_id, Mention.is_read.is_(False))
        .update({Mention.is_read: True, Mention.read_at: now}, synchronize_session=False)
    )
    db.commit()
    return n


def mark_read_bulk(db: Session, user_id, mention_ids) -> int:
    """Mark a set of the user's mentions read — powers thread-level 'mark read' (all a thread's
    mentions at once). Scoped to the user; unknown/foreign ids are ignored."""
    ids = [str(i) for i in (mention_ids or []) if i]
    if not ids:
        return 0
    now = datetime.now(timezone.utc)
    n = (
        db.query(Mention)
        .filter(Mention.mentioned_user_id == user_id, Mention.id.in_(ids), Mention.is_read.is_(False))
        .update({Mention.is_read: True, Mention.read_at: now}, synchronize_session=False)
    )
    db.commit()
    return n


def inbox_threads(db: Session, user_id, *, unread_only: bool = False, limit: int = 200) -> list[dict]:
    """Group the user's mentions into THREADS by target entity (issue / doc / chat), mirroring
    threaded comments. Fetches a recent window, resolves each mention's context (which carries a
    ``thread_key``), and groups preserving newest-activity-first order. Each thread carries its member
    mention contexts, an unread count, and the latest activity for the collapsed row."""
    rows = inbox_items(db, user_id, unread_only=unread_only, limit=limit, offset=0)
    threads: list[dict] = []
    by_key: dict[str, dict] = {}
    for m in rows:
        ctx = resolve_context(db, m)
        key = ctx.get("thread_key") or f"mention:{ctx['id']}"
        t = by_key.get(key)
        if t is None:
            t = {
                "thread_key": key,
                "title": ctx.get("thread_title") or ctx.get("title"),
                "link": ctx.get("link"),
                "source_type": ctx.get("source_type"),
                "latest_at": ctx.get("created_at"),
                "unread": 0,
                "items": [],
            }
            by_key[key] = t
            threads.append(t)  # rows are newest-first → threads land in latest-activity order
        t["items"].append(ctx)
        if not ctx.get("is_read"):
            t["unread"] += 1
    for t in threads:
        t["count"] = len(t["items"])
    return threads


def _snippet(text: Optional[str], limit: int = 140) -> Optional[str]:
    """A short, single-line preview of a mention's source text for the inbox / Slack DM — collapses
    whitespace and truncates with an ellipsis. None/empty in → None out."""
    if not text:
        return None
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def resolve_context(db: Session, mention: Mention) -> dict:
    """Resolve a mention to display fields for the inbox: title, preview, deep-link, author.

    Best-effort — a source deleted out from under a mention yields a graceful stub."""
    from ..models.issue import Issue, Comment
    from ..models.document import Document, DocumentComment
    from ..models.workspace import Workspace

    owner_name = repo_name = None
    if mention.repository_id:
        repo = db.query(Repository).filter(Repository.id == mention.repository_id).first()
        if repo is not None:
            repo_name = repo.name
            owner = db.query(User).filter(User.id == repo.owner_id).first()
            owner_name = owner.username if owner else None

    title = "(source unavailable)"
    link = None
    preview: Optional[str] = None
    # A stable per-conversation key so the inbox can THREAD mentions by their target entity (issue /
    # doc / chat) — mirroring threaded comments. thread_title is the entity's name (no per-mention verb).
    thread_key = f"mention:{mention.id}"
    thread_title: Optional[str] = None

    def issue_link(issue):
        from . import repo_identifier
        return repo_identifier.issue_path(issue, owner_name, repo_name)

    def doc_link(doc_id):
        return f"/{owner_name}/{repo_name}/docs/{doc_id}" if owner_name and repo_name else None

    if mention.source_type in ("issue_body", "issue_comment"):
        issue = None
        if mention.source_type == "issue_body":
            issue = db.query(Issue).filter(Issue.id == mention.source_id).first()
        else:
            c = db.query(Comment).filter(Comment.id == mention.source_id).first()
            if c is not None:
                issue = db.query(Issue).filter(Issue.id == c.issue_id).first()
        if issue is not None:
            verb = "commented on" if mention.source_type == "issue_comment" else "mentioned you in"
            title = f"#{issue.number} {issue.title}"
            thread_key = f"issue:{issue.id}"
            thread_title = title
            link = (issue_link(issue) + ("#comments" if mention.source_type == "issue_comment" else "")) if issue_link(issue) else None
            title = f"{verb} {title}"
            preview = _snippet(c.body) if mention.source_type == "issue_comment" else _snippet(issue.body)
    elif mention.source_type in ("spec_body", "doc_comment"):
        doc_id = mention.source_id
        if mention.source_type == "doc_comment":
            dc = db.query(DocumentComment).filter(DocumentComment.id == mention.source_id).first()
            doc_id = dc.document_id if dc is not None else None
        doc = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
        if doc is not None:
            verb = "commented on" if mention.source_type == "doc_comment" else "mentioned you in"
            title = f"{verb} {doc.title}"
            thread_key = f"doc:{doc_id}"
            thread_title = doc.title
            link = doc_link(doc_id)
            # Repo-less (workspace) spec: no owner/repo, so deep-link to the workspace doc reader instead.
            if link is None and mention.workspace_id:
                ws = db.query(Workspace).filter(Workspace.id == mention.workspace_id).first()
                if ws:
                    link = f"/workspaces/{ws.slug}/docs/{doc_id}"
            if mention.source_type == "doc_comment":
                preview = _snippet(dc.body)
    elif mention.source_type == "doc_share":
        # Someone shared a document with you (e.g. /invite in the Builder). source_id is the doc id;
        # link straight to it — the doc view has an "Open in Builder" affordance to watch it live.
        doc = db.query(Document).filter(Document.id == mention.source_id).first()
        if doc is not None:
            title = f"shared “{doc.title}” with you"
            thread_key = f"doc:{doc.id}"
            thread_title = doc.title
            link = doc_link(mention.source_id)
    elif mention.source_type == "approval_gate":
        # A document-approval gate failed and you're the responsible person. source_id is the doc id;
        # deep-link straight to it — the open-questions panel there carries the gate's question.
        doc = db.query(Document).filter(Document.id == mention.source_id).first()
        if doc is not None:
            title = f"needs your input to approve “{doc.title}”"
            thread_key = f"doc:{doc.id}"
            thread_title = doc.title
            link = doc_link(mention.source_id)
    elif mention.source_type == "chat_ask":
        # The "Ask" CTA on a chat: someone pulled you into a conversation. source_id is the ask
        # message; resolve its session and deep-link to that chat in the Builder (the same
        # /builder?chat=<id> link "Copy session link" uses).
        from ..models.chat_session import ChatSession
        from ..models.session_message import SessionMessage
        msg = db.query(SessionMessage).filter(SessionMessage.id == mention.source_id).first()
        session = (
            db.query(ChatSession).filter(ChatSession.id == msg.session_id).first() if msg else None
        )
        if session is not None:
            label = session.title or "a chat"
            title = f"asked for your input in “{label}”"
            thread_key = f"chat:{session.id}"
            thread_title = label
            # Anchor the deep-link to the ask message so the Builder scrolls to (and highlights) that
            # exact turn — the quoted line lives there — rather than just opening the conversation.
            link = f"/builder?chat={session.id}&msg={msg.id}"
            preview = _snippet(msg.content)

    author = db.query(User).filter(User.id == mention.author_id).first() if mention.author_id else None
    return {
        "id": str(mention.id),
        "source_type": mention.source_type,
        "title": title,
        "thread_key": thread_key,
        "thread_title": thread_title or title,
        "preview": preview,
        "link": link,
        "is_read": mention.is_read,
        "created_at": mention.created_at,
        "author_username": author.username if author else None,
        "author_avatar_url": author.avatar_url if author else None,
    }
