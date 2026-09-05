"""First-class chat sessions (atlas #527).

Workspace-scoped conversations that may or may not be about a spec. A session can be created
empty, chatted into, listed among "past sessions", and later promoted to a spec (Phase 2). The
message store is unified: turns key on ``session_id`` (a spec's own thread is just the session
whose ``document_id`` is set).
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_workspace_full_access  # noqa: F401 (kept for parity/future)
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.chat_session import ChatSession
from ..models.session_message import SessionMessage, SESSION_MESSAGE_ROLES
from ..services import run_stream
from .workspace_scoped import get_workspace_or_404

logger = logging.getLogger(__name__)

router = APIRouter()


class ChatSessionCreate(BaseModel):
    title: Optional[str] = None
    repository_id: Optional[str] = None  # optional project grounding
    product_id: Optional[str] = None     # optional Product scope → replies ground on its Product Model
    document_id: Optional[str] = None    # optional: bind the chat to an existing spec (modify-a-feature)


class ChatMessageIn(BaseModel):
    role: str = "user"
    content: str = ""
    meta: Optional[dict] = None


class AssistantIn(BaseModel):
    # Attached reference docs (e.g. uploaded files ingested as workspace docs) — the assistant grounds
    # on their text so it actually READS what the user attached (atlas #623 follow-up).
    reference_document_ids: Optional[list[str]] = None
    # Deterministic second pass: when the user picks a clarify MCQ option, the client re-calls with
    # the chosen intent so we skip classification and dispatch directly (atlas: chat intent router).
    force_intent: Optional[str] = None


class PromoteIn(BaseModel):
    title: Optional[str] = None
    category_slug: Optional[str] = None  # the spec TYPE to create
    # /spec command: seed a spec_writer draft from the transcript + this extra prompt (else blank doc).
    instruction: Optional[str] = None
    draft: bool = False
    # Attached reference docs (e.g. an uploaded file ingested as a workspace doc) to ground the draft
    # on — otherwise /spec would draft from the transcript alone and lose the file (atlas #625).
    reference_document_ids: Optional[list[str]] = None
    # Skills picked in the chat composer to load for the draft run (atlas #634 P2). None → all active.
    skill_slugs: Optional[list[str]] = None
    # "Save as draft": stage the drafted spec in the DRAFT slot (leave live blank) so it's reviewed +
    # section-merged, instead of the writer auto-applying it to live. Only meaningful with draft=True.
    stage: bool = False


class ChatSessionUpdate(BaseModel):
    title: Optional[str] = None
    folder: Optional[str] = None   # provide to (re)assign; null/"" removes from its folder


class AskIn(BaseModel):
    # The note to leave in the conversation. May itself carry @handles, which are resolved too.
    text: str = ""
    # Explicit recipients from the picker: workspace member usernames + team ids (expanded to members).
    usernames: list[str] = []
    team_ids: list[str] = []


def _topic(session_id) -> str:
    return f"chatsession:{session_id}"


def _session_dict(s: ChatSession, last: Optional[SessionMessage] = None, count: Optional[int] = None,
                  product_name: Optional[str] = None) -> dict:
    pid = str(s.product_id) if getattr(s, "product_id", None) else None
    return {
        "id": str(s.id),
        "workspace_id": str(s.workspace_id) if s.workspace_id else None,
        "repository_id": str(s.repository_id) if s.repository_id else None,
        "document_id": str(s.document_id) if s.document_id else None,
        "product_id": pid,
        # {id, name} so the Builder rail can group chats by product (name is the group key), not just
        # the bare id. name is None if the caller didn't resolve it — the rail falls back to "No product".
        "product": ({"id": pid, "name": product_name} if pid else None),
        "title": s.title,
        "folder": s.folder,
        "created_by_id": str(s.created_by_id) if s.created_by_id else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        "last_message": (last.content or "")[:160] if last is not None else None,
        "message_count": count,
    }


def _msg_dict(m: SessionMessage, author_name: Optional[str]) -> dict:
    return {
        "id": str(m.id),
        "session_id": str(m.session_id) if m.session_id else None,
        "document_id": str(m.document_id) if m.document_id else None,
        "author_id": str(m.author_id) if m.author_id else None,
        "author_username": author_name,
        "role": m.role,
        "content": m.content or "",
        "meta": m.meta or {},
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _session_or_404(session_id: str, db: Session, current_user: User) -> ChatSession:
    """Load a session and verify access: its creator always, otherwise a workspace member."""
    s = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
    if s.created_by_id == current_user.id:
        return s
    if s.workspace_id and s.workspace is not None:
        get_workspace_or_404(s.workspace.slug, db, current_user)  # raises 403/404 if no access
        return s
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


@router.post("/workspaces/{slug}/chat-sessions", status_code=status.HTTP_201_CREATED)
async def create_chat_session(
    slug: str,
    data: ChatSessionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Start a new, empty conversation in a workspace. Optionally ground it in a project."""
    workspace = get_workspace_or_404(slug, db, current_user)
    repository_id = None
    if data.repository_id:
        repo = db.query(Repository).filter(
            Repository.id == data.repository_id, Repository.workspace_id == workspace.id
        ).first()
        if not repo:
            raise HTTPException(status_code=404, detail="Project not found in this workspace")
        repository_id = repo.id
    product_id = None
    if data.product_id:
        from ..models.product import Product
        product = db.query(Product).filter(
            Product.id == data.product_id, Product.workspace_id == workspace.id
        ).first()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found in this workspace")
        product_id = product.id
    document_id = None
    if data.document_id:
        from ..models.document import Document
        doc = db.query(Document).filter(
            Document.id == data.document_id, Document.workspace_id == workspace.id
        ).first()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found in this workspace")
        document_id = doc.id
    s = ChatSession(
        workspace_id=workspace.id,
        repository_id=repository_id,
        product_id=product_id,
        document_id=document_id,
        title=(data.title or None),
        created_by_id=current_user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _session_dict(s)


@router.get("/workspaces/{slug}/chat-sessions")
async def list_chat_sessions(
    slug: str,
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Past sessions in this workspace, most-recently-active first, each with a short preview."""
    workspace = get_workspace_or_404(slug, db, current_user)
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.workspace_id == workspace.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(limit)
        .all()
    )
    # Batch-resolve product names so the rail can group chats by product (atlas #675 follow-up) — one
    # query for all the sessions' product_ids instead of N.
    pids = {s.product_id for s in sessions if getattr(s, "product_id", None)}
    pnames = {}
    if pids:
        from ..models.product import Product  # local import (mirrors create_chat_session) — Product
        pnames = {p.id: p.name for p in db.query(Product.id, Product.name).filter(Product.id.in_(pids)).all()}
    out = []
    for s in sessions:
        last = (
            db.query(SessionMessage)
            .filter(SessionMessage.session_id == s.id)
            .order_by(SessionMessage.created_at.desc())
            .first()
        )
        count = db.query(SessionMessage).filter(SessionMessage.session_id == s.id).count()
        out.append(_session_dict(s, last=last, count=count,
                                 product_name=pnames.get(s.product_id) if getattr(s, "product_id", None) else None))
    return {"sessions": out}


@router.get("/chat-sessions/{session_id}")
async def get_chat_session(
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = _session_or_404(session_id, db, current_user)
    return _session_dict(s)


@router.patch("/chat-sessions/{session_id}")
async def rename_chat_session(
    session_id: str,
    data: ChatSessionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a chat session — its title and/or its folder (for grouping in the Chats rail). Only the
    fields explicitly provided change; folder = null/"" removes it from its folder."""
    s = _session_or_404(session_id, db, current_user)
    provided = data.model_fields_set
    changed = False
    if "title" in provided:
        s.title = ((data.title or "").strip()[:200]) or None
        changed = True
    if "folder" in provided:
        s.folder = ((data.folder or "").strip()[:100]) or None
        changed = True
    if changed:
        db.commit()
        db.refresh(s)
    return _session_dict(s)


@router.delete("/chat-sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_session(
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a chat session (its messages cascade). A session already promoted to a spec backs a
    real document — refuse here so deleting a chat can't silently orphan/remove a spec."""
    s = _session_or_404(session_id, db, current_user)
    if s.document_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This chat was promoted to a spec — delete the spec instead.",
        )
    db.delete(s)  # messages cascade via the relationship's delete-orphan
    db.commit()
    return None


@router.get("/chat-sessions/{session_id}/messages")
async def list_chat_messages(
    session_id: str,
    limit: int = Query(300, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = _session_or_404(session_id, db, current_user)
    rows = (
        db.query(SessionMessage)
        .filter(SessionMessage.session_id == s.id)
        .order_by(SessionMessage.created_at.asc())
        .limit(limit)
        .all()
    )
    ids = {r.author_id for r in rows if r.author_id}
    names = {u.id: u.username for u in (db.query(User).filter(User.id.in_(ids)).all() if ids else [])}
    return {"messages": [_msg_dict(m, names.get(m.author_id)) for m in rows]}


@router.post("/chat-sessions/{session_id}/messages", status_code=status.HTTP_201_CREATED)
async def post_chat_message(
    session_id: str,
    data: ChatMessageIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Append a turn and fan it out live to participants on topic ``chatsession:{id}``."""
    s = _session_or_404(session_id, db, current_user)
    role = data.role if data.role in SESSION_MESSAGE_ROLES else "user"
    content = (data.content or "").strip()
    if not content and not (data.meta or {}):
        raise HTTPException(status_code=422, detail="Empty message")

    msg = SessionMessage(
        session_id=s.id,
        document_id=s.document_id,  # keeps the spec's own thread in sync once promoted
        author_id=current_user.id,
        role=role,
        content=content,
        meta=data.meta or None,
    )
    db.add(msg)
    # First user turn names an untitled session, so "past sessions" reads sensibly.
    if not s.title and role == "user" and content:
        s.title = content[:80]
    from sqlalchemy import func as _func
    s.updated_at = _func.now()
    db.commit()
    db.refresh(msg)

    payload = _msg_dict(msg, current_user.username)
    try:  # best-effort live fan-out; the stored row is the source of truth for replay
        run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                           repo_id=s.repository_id)
    except Exception:  # pragma: no cover
        pass
    return payload


class ForkIn(BaseModel):
    message_id: Optional[str] = None   # fork up to & including this message; omit = the whole thread
    title: Optional[str] = None


@router.post("/chat-sessions/{session_id}/fork", status_code=status.HTTP_201_CREATED)
async def fork_session(
    session_id: str,
    data: ForkIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Branch a conversation into a NEW chat seeded with the messages up to (and including)
    ``message_id`` — or the whole thread if omitted (ChatGPT-style fork). The fork is a fresh,
    UNATTACHED chat (no document_id): explore a different direction without touching the original
    or its spec. Copied messages drop their meta so a stale draft-action card can't reference the
    original spec's draft."""
    s = _session_or_404(session_id, db, current_user)
    msgs = (db.query(SessionMessage)
            .filter(SessionMessage.session_id == s.id)
            .order_by(SessionMessage.created_at.asc(), SessionMessage.id.asc()).all())
    if data.message_id:
        idx = next((i for i, m in enumerate(msgs) if str(m.id) == str(data.message_id)), None)
        if idx is not None:
            msgs = msgs[:idx + 1]

    title = (data.title or f"{s.title or 'Chat'} (fork)")[:200]
    fork = ChatSession(workspace_id=s.workspace_id, repository_id=s.repository_id,
                       created_by_id=current_user.id, title=title, document_id=None)
    db.add(fork)
    db.flush()
    for m in msgs:
        db.add(SessionMessage(session_id=fork.id, document_id=None, author_id=m.author_id,
                              role=m.role, content=m.content, meta=None))
    db.commit()
    db.refresh(fork)
    return _session_dict(fork, count=len(msgs))


@router.post("/chat-sessions/{session_id}/ask", status_code=status.HTTP_201_CREATED)
async def ask_in_session(
    session_id: str,
    data: AskIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ask a person/team about this conversation. Posts the note as a turn (so it's in the
    transcript) and files an inbox mention — plus a best-effort Slack DM — for each recipient
    via the shared mention pipeline (source_type ``chat_ask``)."""
    from ..services import mentions
    from ..models.team import Team, TeamMember

    s = _session_or_404(session_id, db, current_user)
    note = (data.text or "").strip()
    if not note:
        raise HTTPException(status_code=422, detail="Add a note for the people you're asking.")

    # Recipients = explicit picker usernames ∪ @handles typed in the note ∪ expanded team members.
    handles = {h for h in (data.usernames or []) if h} | mentions.extract_mention_handles(note)
    user_ids: set = set()
    if handles:
        for u in db.query(User).filter(User.username.in_(handles)).all():
            user_ids.add(u.id)
    if data.team_ids and s.workspace_id:
        rows = (
            db.query(TeamMember.user_id)
            .join(Team, Team.id == TeamMember.team_id)
            .filter(Team.workspace_id == s.workspace_id, Team.id.in_(data.team_ids))
            .all()
        )
        for (uid,) in rows:
            user_ids.add(uid)
    user_ids.discard(current_user.id)
    if not user_ids:
        raise HTTPException(status_code=422, detail="Mention at least one teammate or team to notify.")

    # Post the ask as a real turn, so the mention has a stable per-ask source and the note is in context.
    msg = SessionMessage(
        session_id=s.id,
        document_id=s.document_id,
        author_id=current_user.id,
        role="user",
        content=note,
        meta={"ask": True},
    )
    db.add(msg)
    db.flush()  # need msg.id before filing the mentions against it
    new_ids = mentions.create_ask_mentions(
        db,
        source_id=msg.id,
        workspace_id=s.workspace_id,
        author_id=current_user.id,
        user_ids=list(user_ids),
    )
    from sqlalchemy import func as _func
    s.updated_at = _func.now()
    db.commit()
    db.refresh(msg)

    mentions.notify_new_mentions(new_ids)  # post-commit, best-effort Slack DMs

    payload = _msg_dict(msg, current_user.username)
    try:  # best-effort live fan-out to anyone watching the conversation
        run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                           repo_id=s.repository_id)
    except Exception:  # pragma: no cover
        pass
    return {"message": payload, "notified": len(new_ids)}


# The one tool the chat assistant may call: turn the user's request into a downloadable file. The
# model decides (tool_choice=auto) — "make me a markdown file about X" → a create_file call whose
# `content` is the full document; we persist it as a workspace file and hang it on the message meta,
# and the transcript renders a download card. No slash command — ChatGPT-style tool use.
_CREATE_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "create_file",
        "description": (
            "Create a downloadable file for the user. Call this whenever the user asks to generate, "
            "write, export, save, or download a document or file (e.g. 'make a markdown file about…', "
            "'export this as .md', 'give me a downloadable doc'). Put the COMPLETE file body in "
            "`content` — never summarize or truncate it. Do NOT call this to turn the conversation "
            "into a SPEC (e.g. 'convert this to a spec', 'make this a spec', 'lets spec this') — that "
            "is a separate action (the /spec command), NOT a downloadable file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string",
                             "description": "Short, descriptive file name with extension, e.g. 'release-notes.md'."},
                "content": {"type": "string", "description": "The full file contents, as Markdown."},
            },
            "required": ["filename", "content"],
        },
    },
}


def _create_ws_markdown_file(db: Session, *, workspace_id, uploader_id, name: str, data: bytes):
    """Persist ``data`` as a workspace FileAsset + first FileVersion (bytes in the object store),
    mirroring the upload path so the existing GET /workspaces/{slug}/files/{id}/download serves it.
    Returns the FileAsset. Flushes but does NOT commit — the caller owns the transaction."""
    import hashlib
    import uuid as _uuid
    from ..models.file import FileAsset, FileVersion
    from ..services.object_store import blob_store, make_key

    storage_key = make_key(f"files/ws/{workspace_id}/{_uuid.uuid4()}", name)
    blob_store.put_bytes(storage_key, data, "text/markdown")
    asset = FileAsset(workspace_id=workspace_id, repository_id=None, folder_id=None,
                      name=name, uploader_id=uploader_id)
    db.add(asset)
    db.flush()
    version = FileVersion(file_asset_id=asset.id, version_number=1, storage_key=storage_key,
                          mime_type="text/markdown", size_bytes=len(data),
                          checksum=hashlib.sha256(data).hexdigest(), uploader_id=uploader_id)
    db.add(version)
    db.flush()
    asset.current_version_id = version.id
    return asset


_ASSISTANT_SYSTEM = (
    "You are a helpful product and software assistant inside a spec/project tool. Answer the "
    "user's latest message using the conversation so far. Be concise and concrete. If the "
    "conversation is converging on something buildable, you may suggest turning it into a spec."
)


_REQ_ID_RE = __import__("re").compile(r"\b((?:FR|NFR|AC|G|NG)-\d+)\b")


def _id_sort_key(x: str):
    """Sort requirement ids naturally: FR-2 before FR-10 (prefix, then numeric)."""
    try:
        p, n = x.split("-", 1)
        return (p, int(n))
    except Exception:
        return (x, 0)


def _edit_impact(db: Session, document, draft_body: str) -> Optional[dict]:
    """Compact impact summary of a staged chat edit vs the LIVE spec, so the human sees the blast
    radius before publishing (atlas — impact preview). In-process: a requirement-id delta (which
    FR/NFR/AC/G/NG ids the edit drops or adds — the high-signal, risky bit) plus a section-change
    count via ``section_merge.diff_sections``. No graph-svc dependency. Returns None for a first draft
    (no live text) or a no-op edit."""
    from ..models.document import DocumentRevision
    from ..services import section_merge
    live_rev = (db.query(DocumentRevision)
                .filter(DocumentRevision.id == document.current_revision_id).first()
                if document.current_revision_id else None)
    live = ((live_rev.content_text if live_rev else "") or "").strip()
    if not live:
        return None  # first draft — nothing to compare against
    draft = (draft_body or "").strip()
    live_ids, draft_ids = set(_REQ_ID_RE.findall(live)), set(_REQ_ID_RE.findall(draft))
    removed = sorted(live_ids - draft_ids, key=_id_sort_key)
    added = sorted(draft_ids - live_ids, key=_id_sort_key)
    try:
        changed = [x for x in section_merge.diff_sections(live, draft) if x.get("status") != "unchanged"]
    except Exception:  # diffing is best-effort — never block staging
        changed = []
    counts = {k: sum(1 for x in changed if x.get("status") == k) for k in ("added", "modified", "removed")}
    if not removed and not added and not changed:
        return None
    return {"removed_ids": removed[:20], "added_ids": added[:20], "sections": counts}


def _product_model_grounding(product) -> Optional[tuple]:
    """Render a product's confirmed Product Model (else its draft) as a compact grounding block +
    a citation source, so a product-scoped chat answers FROM the model (atlas — Flow 2 / enhance).
    Returns (context_text, source_dict) or None when the product has no model yet."""
    model = getattr(product, "model", None) or getattr(product, "model_draft", None)
    if not isinstance(model, dict) or not model:
        return None
    import json as _json
    parts = [f"# Product: {product.name}"]
    thesis = (model.get("thesis") or "").strip() if isinstance(model.get("thesis"), str) else model.get("thesis")
    if thesis:
        parts.append(f"Thesis: {thesis}")
    ident = model.get("identity")
    if ident:
        parts.append("Identity: " + (ident if isinstance(ident, str) else _json.dumps(ident)))
    for key, label in (("personas", "Personas"), ("features", "Features"), ("glossary", "Glossary"),
                       ("decisions", "Decisions"), ("assumptions", "Assumptions"),
                       ("open_questions", "Open questions")):
        items = model.get(key) or []
        if not isinstance(items, list) or not items:
            continue
        lines = []
        for it in items[:30]:
            if isinstance(it, dict):
                name = (it.get("name") or it.get("term") or it.get("title") or "").strip()
                desc = (it.get("description") or it.get("definition") or it.get("text")
                        or it.get("rationale") or "").strip()
                lines.append(f"- {name}: {desc}".rstrip(": ").strip())
            else:
                lines.append(f"- {it}")
        parts.append(f"{label}:\n" + "\n".join(lines))
    text = "\n\n".join(p for p in parts if p).strip()[:8000]
    if not text:
        return None
    source = {"id": str(product.id), "title": f"{product.name} — Product Model", "kind": "product"}
    return text, source


def _try_spec_edit(db: Session, s: ChatSession, current_user: User, ref_ids: list) -> Optional[dict]:
    """When this chat is attached to a spec, a message that intends to CHANGE the spec should actually
    edit it — stage the change as a draft to review — instead of only replying (atlas). Classify the
    latest user message; on ``spec_edit`` (confident), refine the doc and stage the result as its
    working draft, then persist + return an assistant message carrying the draft in ``meta`` so the
    chat can offer Publish/Discard and the Spec tab can refresh. Returns None (fall through to a plain
    reply) for any non-edit intent, no API key, or error — never raises into the turn."""
    from ..models.document import Document, DocumentRevision
    from ..services import intent_router, spec_refine, ai_stage_resolver
    try:
        document = db.query(Document).filter(Document.id == s.document_id).first()
        if document is None or not document.current_revision_id:
            return None
        last = (db.query(SessionMessage)
                .filter(SessionMessage.session_id == s.id, SessionMessage.role == "user")
                .order_by(SessionMessage.created_at.desc()).first())
        prompt = (last.content or "").strip() if last else ""
        if not prompt:
            return None
        repository = (db.query(Repository).filter(Repository.id == document.repository_id).first()
                      if document.repository_id else None)
        creds = (ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
                 if repository is not None
                 else ai_stage_resolver.effective_creds(db, document.workspace_id, "spec_writer"))
        if not creds.api_key:
            return None
        cls = intent_router.classify(prompt, model=creds.model, api_key=creds.api_key,
                                     context=f"spec '{document.title}'", fallback="qa")
        if cls.get("intent") != "spec_edit" or float(cls.get("confidence", 0)) < 0.6:
            return None

        ws_slug = s.workspace.slug if s.workspace is not None else None
        result = spec_refine.refine_body(
            db, document, repository, instruction=prompt,
            reference_document_ids=([str(r) for r in ref_ids] or None),
            workspace_id=document.workspace_id, workspace_slug=ws_slug)
        revised = ((result or {}).get("revised_body") or "").strip()
        if not revised:
            return None
        summary = ((result or {}).get("summary") or "").strip()
        draft = spec_refine.stage_draft_revision(
            db, document, revised, editor_id=current_user.id,
            summary=(summary or "Edited via chat")[:200])
        cur = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id).first()
        live_num = cur.revision_number if cur else None

        content = (f"Updated **{document.title}** and staged it as a draft"
                   + (f" (v{draft.revision_number})" if draft.revision_number else "")
                   + " — review it in the Spec tab, then Publish or Discard below."
                   + (f"\n\n{summary}" if summary else ""))
        meta = {"spec_updated": True, "draft": True, "document_id": str(document.id),
                "draft_revision_id": str(draft.id), "draft_number": draft.revision_number,
                "live_number": live_num}
        impact = _edit_impact(db, document, revised)  # blast radius, shown before Publish/Discard
        if impact:
            meta["impact"] = impact
        msg = SessionMessage(session_id=s.id, document_id=s.document_id, author_id=None,
                             role="assistant", content=content, meta=meta)
        db.add(msg)
        from sqlalchemy import func as _func
        s.updated_at = _func.now()
        db.commit()
        db.refresh(msg)
        payload = _msg_dict(msg, None)
        try:
            run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                               repo_id=s.repository_id)
        except Exception:  # pragma: no cover
            pass
        return payload
    except Exception:  # never let a spec-edit attempt break the chat — fall back to a plain reply
        logger.debug("chat spec-edit failed; falling back to conversational reply", exc_info=True)
        db.rollback()
        return None


def _try_enhance(db: Session, s: ChatSession, current_user: User, ref_ids: list) -> Optional[dict]:
    """Product-scoped ENHANCE (atlas — Flow 2 increment 2): a "change feature X" request against a
    product's spec runs the governed loop instead of a bare edit — capture a :class:`ChangeEvent`
    (the signal + audit trail), analyze its impact, draft a proposed revision via the shared refine
    engine (``change_loop.propose``), and STAGE it as the doc's draft so the human reviews impact and
    Publish/Discards (agent-drafts / human-confirms). Target spec = the bound doc, else the product's
    most-recently-updated spec. Returns a message payload, or None to fall through to a plain reply."""
    from ..models.document import Document, DocumentRevision
    from ..models.change_event import ChangeEvent
    from ..services import spec_refine, impact_analysis, change_loop
    from sqlalchemy import func as _func
    try:
        last = (db.query(SessionMessage)
                .filter(SessionMessage.session_id == s.id, SessionMessage.role == "user")
                .order_by(SessionMessage.created_at.desc()).first())
        prompt = (last.content or "").strip() if last else ""
        if not prompt:
            return None
        # Resolve which spec this change targets: the bound doc, else the product's most-recent spec.
        target = (db.query(Document).filter(Document.id == s.document_id).first()
                  if s.document_id else None)
        if target is None and getattr(s, "product_id", None):
            target = (db.query(Document)
                      .filter(Document.product_id == s.product_id,
                              Document.workspace_id == s.workspace_id,
                              Document.current_revision_id.isnot(None))
                      .order_by(Document.updated_at.desc()).first())
        if target is None:
            return None  # no spec to change yet → fall through (the grounded reply can guide)

        # Capture the change as a governed ChangeEvent + analyze impact (both best-effort).
        n = db.query(ChangeEvent).filter(ChangeEvent.document_id == target.id).count()
        ce = ChangeEvent(workspace_id=s.workspace_id, document_id=target.id, ref=f"CHG-{n + 1}",
                         title=prompt[:500], source="chat", source_material=prompt,
                         status="impact_required", created_by=current_user.id)
        db.add(ce)
        db.flush()
        try:
            impact_analysis.analyze(db, ce)
        except Exception:  # pragma: no cover - impact is best-effort
            logger.debug("enhance: impact analysis failed", exc_info=True)
        # Draft a proposed revision from the change (shared refine engine; commits ce.proposal).
        proposal = {}
        try:
            proposal = change_loop.propose(db, ce) or {}
        except Exception:  # pragma: no cover
            logger.debug("enhance: propose failed", exc_info=True)
        revised = (proposal.get("revised_body") or "").strip()
        ce_meta = {"id": str(ce.id), "ref": ce.ref, "document_id": str(target.id)}

        if not revised:
            # Captured + analyzed, but no draftable revision (e.g. creds off) — surface the governed
            # capture so the signal isn't lost; the user can edit the spec directly.
            content = (f"Captured **{ce.ref}** against **{target.title}** and analyzed its impact, but "
                       "I couldn't auto-draft a revision — open the spec to make the change.")
            meta = {"change_event": ce_meta}
        else:
            summary = (proposal.get("summary") or f"Proposed revision for {ce.ref}").strip()[:200]
            draft = spec_refine.stage_draft_revision(
                db, target, revised, editor_id=current_user.id, summary=summary)
            cur = db.query(DocumentRevision).filter(
                DocumentRevision.id == target.current_revision_id).first()
            live_num = cur.revision_number if cur else None
            content = (f"Captured **{ce.ref}** and staged a proposed revision of **{target.title}**"
                       + (f" (v{draft.revision_number})" if draft.revision_number else "")
                       + " — review the impact + Publish or Discard below."
                       + (f"\n\n{summary}" if summary else ""))
            meta = {"spec_updated": True, "draft": True, "document_id": str(target.id),
                    "draft_revision_id": str(draft.id), "draft_number": draft.revision_number,
                    "live_number": live_num, "change_event": ce_meta}
            impact = _edit_impact(db, target, revised)  # #2 preview: dropped/added ids + sections
            if impact:
                meta["impact"] = impact

        msg = SessionMessage(session_id=s.id, document_id=s.document_id, author_id=None,
                             role="assistant", content=content, meta=meta)
        db.add(msg)
        s.updated_at = _func.now()
        db.commit()
        db.refresh(msg)
        payload = _msg_dict(msg, None)
        try:
            run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                               repo_id=s.repository_id)
        except Exception:  # pragma: no cover
            pass
        return payload
    except Exception:  # never break the chat — fall back to a plain reply
        logger.debug("chat enhance failed; falling back to conversational reply", exc_info=True)
        db.rollback()
        return None


# ── Chat intent front door (atlas: one classify → dispatch) ───────────────────────────────────────
# Instead of brittle keyword/command matching + a create_file tool that grabbed "make this a spec",
# classify the message ONCE into a small, state-dependent menu, then dispatch. Ambiguous → an MCQ
# the user picks (second pass re-routes deterministically via ``force_intent``). Fail-open: no creds
# or any error → fall through to a plain reply.
_CHAT_INTENTS_UNBOUND = {
    "spec_create": "turn THIS conversation into a spec / product specification (convert, draft a spec)",
    "search": "search across ALL specs in the workspace for something",
    "file": "produce a downloadable file/document to save or export (e.g. a .md file)",
    "chat": "ask a question, discuss, or brainstorm — no spec/file action",
    "clarify": "genuinely ambiguous between the above",
}
_CHAT_INTENTS_BOUND = {
    "spec_edit": "change or refine the spec THIS chat is attached to (add/fix/extend requirements, sections, scope)",
    "search": "search across ALL specs in the workspace for something",
    "file": "produce a downloadable file/document to save or export (e.g. a .md file)",
    "chat": "ask a question, discuss, or brainstorm — no spec/file action",
    "clarify": "genuinely ambiguous between the above",
}
# Product-scoped chat (atlas — Flow 2 / enhance): a "change feature X" goes through the governed
# enhance loop (ChangeEvent → impact → proposed revision) rather than a bare edit.
_CHAT_INTENTS_PRODUCT = {
    "enhance": "change/add/modify a feature, requirement, or scope of THIS product (edits its spec)",
    "spec_create": "turn THIS conversation into a NEW spec for the product",
    "search": "search across ALL specs in the workspace for something",
    "file": "produce a downloadable file/document to save or export (e.g. a .md file)",
    "chat": "ask a question, discuss, or brainstorm about the product — no change",
    "clarify": "genuinely ambiguous between the above",
}
# The clarify MCQ chips (label shown; intent sent back as force_intent for the deterministic 2nd pass).
_CLARIFY_OPTS = {
    "spec_create": {"label": "Turn this into a spec", "intent": "spec_create"},
    "spec_edit": {"label": "Edit the attached spec", "intent": "spec_edit"},
    "enhance": {"label": "Change the product's spec", "intent": "enhance"},
    "search": {"label": "Search all specs", "intent": "search"},
    "chat": {"label": "Just answer / discuss", "intent": "chat"},
}


def _router_creds(db: Session, s: ChatSession):
    """Creds for the chat intent router — its OWN ``chat_intent`` stage (customizable in AI Models),
    falling back to ``spec_writer`` so classification works before an admin configures chat_intent
    (customizable, no out-of-box regression)."""
    from ..services import ai_stage_resolver
    repo = (db.query(Repository).filter(Repository.id == s.repository_id).first()
            if s.repository_id else None)

    def _resolve(stage: str):
        if repo is not None:
            return ai_stage_resolver.effective_creds_for_repository(db, repo, stage)
        if s.workspace_id:
            return ai_stage_resolver.effective_creds(db, s.workspace_id, stage)
        return None

    creds = _resolve("chat_intent")
    if creds is None or not creds.api_key:
        creds = _resolve("spec_writer")
    return creds


def _action_message(s: ChatSession, action: str, query: Optional[str] = None) -> dict:
    """A non-persisted signal turn the client acts on (promote / open_search) — the action carries
    its own UI, so we don't clutter the transcript with an extra stored line."""
    meta = {"action": action}
    if query:
        meta["query"] = query
    return {"id": f"route-{action}", "role": "system", "content": "", "created_at": None, "meta": meta}


def _clarify_message(db: Session, s: ChatSession, bound: bool) -> dict:
    """Persist an assistant turn offering MCQ chips; the client sends the chosen intent as
    ``force_intent`` for a deterministic second pass."""
    if getattr(s, "product_id", None):
        keys = ["enhance", "search", "chat"]
    else:
        keys = (["spec_edit", "search", "chat"] if bound else ["spec_create", "search", "chat"])
    msg = SessionMessage(
        session_id=s.id, document_id=s.document_id, author_id=None, role="assistant",
        content="I can take that a few ways — which did you mean?",
        meta={"clarify": {"options": [_CLARIFY_OPTS[k] for k in keys]}})
    db.add(msg)
    from sqlalchemy import func as _func
    s.updated_at = _func.now()
    db.commit()
    db.refresh(msg)
    payload = _msg_dict(msg, None)
    try:
        run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload}, repo_id=s.repository_id)
    except Exception:  # pragma: no cover
        pass
    return payload


def _route_chat(db: Session, s: ChatSession, current_user: User, ref_ids: list, body) -> Optional[dict]:
    """Classify the latest message → dispatch. Returns a final payload for spec_edit/spec_create/
    search/clarify, or None meaning 'fall through to the plain create_file/chat reply'."""
    from ..services import intent_router
    bound = bool(s.document_id)
    product = bool(getattr(s, "product_id", None))
    force = (body.force_intent if body else None)
    intent = force if force in {"spec_create", "spec_edit", "enhance", "search", "file", "chat"} else None

    if intent is None:
        last = (db.query(SessionMessage)
                .filter(SessionMessage.session_id == s.id, SessionMessage.role == "user")
                .order_by(SessionMessage.created_at.desc()).first())
        prompt = (last.content or "").strip() if last else ""
        creds = _router_creds(db, s)
        if not prompt or creds is None or not creds.api_key:
            # Can't classify without creds — preserve prior behavior (bound → try edit; else reply).
            return _try_spec_edit(db, s, current_user, ref_ids) if bound else None
        # Editable classifier instruction (Prompts UI / Agents tab); the menu + JSON contract are code.
        from ..services import prompt_registry
        try:
            router_system = prompt_registry.resolve_for_workspace(db, "chat.intent_router", s.workspace).system
        except Exception:
            router_system = None
        menu = _CHAT_INTENTS_PRODUCT if product else (_CHAT_INTENTS_BOUND if bound else _CHAT_INTENTS_UNBOUND)
        cls = intent_router.classify(
            prompt, model=creds.model, api_key=creds.api_key, intents=menu,
            context=("this chat is about a product" if product
                     else "this chat is attached to a spec" if bound else "this chat has no spec yet"),
            fallback="chat", system=router_system)
        intent = cls["intent"] if float(cls.get("confidence", 0)) >= 0.6 else "clarify"

    if intent == "enhance":
        # Governed change loop; if the target spec can't be resolved, fall back to a bare edit (bound)
        # or a plain reply.
        return _try_enhance(db, s, current_user, ref_ids) or (
            _try_spec_edit(db, s, current_user, ref_ids) if bound else None)
    if intent == "spec_edit":
        return _try_spec_edit(db, s, current_user, ref_ids)          # None → plain reply
    if intent == "spec_create":
        return _action_message(s, "promote") if not bound else _try_spec_edit(db, s, current_user, ref_ids)
    if intent == "search":
        return _action_message(s, "open_search")
    if intent == "clarify":
        return _clarify_message(db, s, bound)
    return None   # file / chat → the existing create_file + reply path


@router.post("/chat-sessions/{session_id}/assistant", status_code=status.HTTP_201_CREATED)
async def assistant_reply(
    session_id: str,
    body: Optional[AssistantIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate + persist an assistant turn from the conversation so far, so a general chat
    actually replies. Best-effort: if the LLM is unavailable, a system note is stored instead.
    Attached reference docs (``reference_document_ids``) are injected as grounding so the assistant
    reads uploaded files, not just their names."""
    from ..services import llm_router
    s = _session_or_404(session_id, db, current_user)
    ref_ids = (body.reference_document_ids if body else None) or []

    # Intent front door (atlas): one classify → dispatch. Catches spec_create ("turn this into a
    # spec" → draft, not a stray .md), spec_edit (change the attached spec), search, and ambiguity
    # (→ MCQ). file/chat fall through to the create_file + reply path below. Fail-open by design.
    routed = _route_chat(db, s, current_user, ref_ids, body)
    if routed is not None:
        return routed

    history = (
        db.query(SessionMessage)
        .filter(SessionMessage.session_id == s.id)
        .order_by(SessionMessage.created_at.asc())
        .limit(40)
        .all()
    )
    transcript = "\n".join(f"{m.role}: {m.content}" for m in history if (m.content or "").strip())

    # Ground the reply on (a) the spec this chat is attached to and (b) any attached reference docs —
    # and RECORD which sources were injected so the answer can cite them (grounding chips). Honest by
    # construction: only sources actually placed in the prompt are recorded.
    from ..models.document import Document, DocumentRevision
    context = ""
    grounding_docs: list[dict] = []

    def _doc_text(doc, limit: int) -> str:
        if doc is None or not getattr(doc, "current_revision_id", None):
            return ""
        rev = db.query(DocumentRevision).filter(
            DocumentRevision.id == doc.current_revision_id).first()
        return ((rev.content_text if rev else "") or "").strip()[:limit]

    # (a0) The product this chat is scoped to — ground the answer on its Product Model, the source of
    # truth for the product (Flow 2 / enhance). Injected first so it frames everything below.
    if getattr(s, "product_id", None):
        from ..models.product import Product
        product = db.query(Product).filter(Product.id == s.product_id).first()
        pg = _product_model_grounding(product) if product else None
        if pg:
            context += ("This chat is about a product — ground your answer in its Product Model (the "
                        "source of truth); if the model doesn't cover the question, say so:\n\n"
                        f"{pg[0]}\n\n")
            grounding_docs.append(pg[1])

    # (a) The bound spec — a spec-attached chat should answer FROM the spec, not ignore it.
    if s.document_id:
        spec = db.query(Document).filter(Document.id == s.document_id).first()
        spec_text = _doc_text(spec, 8000)
        if spec_text:
            context += (f"The spec this chat is attached to — answer FROM it when relevant:\n\n"
                        f"# {spec.title}\n{spec_text}\n\n")
            grounding_docs.append({"id": str(spec.id), "title": spec.title or "Spec"})

    # (b) Attached reference docs (workspace-siblings only), so the agent reads the upload.
    if ref_ids and s.workspace_id:
        blocks: list[str] = []
        for rid in ref_ids[:10]:
            doc = db.query(Document).filter(
                Document.id == rid, Document.workspace_id == s.workspace_id).first()
            text = _doc_text(doc, 6000)
            if text:
                blocks.append(f"# {doc.title}\n{text}")
                grounding_docs.append({"id": str(doc.id), "title": doc.title or "Document"})
        if blocks:
            context += ("The user attached these reference documents — use them as context:\n\n"
                        + "\n\n---\n\n".join(blocks) + "\n\n")

    prompt = context + transcript + "\nassistant:"
    import json as _json
    file_meta = None
    reply = None
    # Let the model choose: a normal reply, OR a create_file tool call when the user asks for a file
    # (ChatGPT-style — no slash command). On tool-support/proxy failure we fall back to a plain
    # completion below, so adding the tool never regresses ordinary replies.
    msg_obj = (llm_router.complete_with_tools(
        _ASSISTANT_SYSTEM, prompt, tools=[_CREATE_FILE_TOOL],
        workspace_slug=(s.workspace.slug if s.workspace is not None else None),
    ) if transcript else None)
    if msg_obj is not None:
        for tc in (getattr(msg_obj, "tool_calls", None) or []):
            fn = getattr(tc, "function", None)
            if getattr(fn, "name", None) != "create_file" or not s.workspace_id:
                continue
            raw = getattr(fn, "arguments", None)
            try:
                args = raw if isinstance(raw, dict) else _json.loads(raw or "{}")
            except Exception:
                continue
            name = (args.get("filename") or "document.md").strip() or "document.md"
            if not name.lower().endswith(".md"):
                name = f"{name}.md"
            data = (args.get("content") or "").encode("utf-8")
            asset = _create_ws_markdown_file(db, workspace_id=s.workspace_id,
                                             uploader_id=current_user.id, name=name, data=data)
            file_meta = {"file": {"id": str(asset.id), "name": asset.name,
                                  "mime_type": "text/markdown", "size_bytes": len(data)}}
            reply = getattr(msg_obj, "content", None) or f"Generated **{asset.name}** — download below."
            break
        if reply is None:
            reply = getattr(msg_obj, "content", None)
    if reply is None and transcript:
        reply = llm_router.complete(_ASSISTANT_SYSTEM, prompt)

    role = "assistant" if reply else "system"
    content = reply or "The assistant is unavailable right now — your message is saved."
    # Cite the grounding actually used (dedup by id, preserve order) so the answer shows its sources.
    meta = dict(file_meta or {})
    if reply and grounding_docs:
        seen: set[str] = set()
        uniq: list[dict] = []
        for d in grounding_docs:
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            uniq.append(d)
        meta["grounding"] = {"docs": uniq}
    msg = SessionMessage(session_id=s.id, document_id=s.document_id, author_id=None,
                         role=role, content=content, meta=(meta or None))
    db.add(msg)
    from sqlalchemy import func as _func
    s.updated_at = _func.now()
    db.commit()
    db.refresh(msg)
    payload = _msg_dict(msg, None)
    try:
        run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                           repo_id=s.repository_id)
    except Exception:  # pragma: no cover
        pass
    return payload


def _latest_spec_draft(msgs) -> Optional[str]:
    """The most recent assistant turn that already looks like a drafted spec — substantial and
    structured (markdown headings, or several bulleted/numbered sections). ``/spec`` reproduces THIS
    so the drafted spec matches what the user just saw, instead of the writer re-deriving a different
    one. Returns None when no assistant turn qualifies (then we fall back to whole-conversation draft)."""
    import re
    for m in reversed(list(msgs)):
        if (m.role or "") != "assistant":
            continue
        text = (m.content or "").strip()
        if len(text) < 200:
            continue
        headings = len(re.findall(r"(?m)^\s{0,3}#{1,6}\s+\S", text))
        bullets = len(re.findall(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+\S", text))
        if headings >= 2 or (headings >= 1 and bullets >= 3) or bullets >= 6:
            return text
    return None


@router.post("/chat-sessions/{session_id}/promote")
async def promote_to_spec(
    session_id: str,
    data: PromoteIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Turn a session into a spec: create a Document of the chosen type, attach this conversation to
    it (re-point the messages), and link the session.

    Two modes: with ``draft`` (the /spec command), seed a ``spec_writer`` run from the transcript +
    the optional ``instruction`` so the new spec streams in a first draft. Without ``draft`` (legacy),
    the doc is created blank — the transcript is context and the human authors the spec."""
    from ..models.document import Document, DocumentRevision, ContextType
    from ..services import document_categories

    s = _session_or_404(session_id, db, current_user)

    # Already promoted: for the /spec command (draft=True) RE-DRAFT against the existing doc rather
    # than no-op — so re-running /spec redrafts from the (updated) conversation and, crucially,
    # RECOVERS a spec whose first draft run failed and left the doc blank (there's otherwise no UI
    # path back to a drafted spec). Without draft (legacy blank promote) it stays a no-op so we never
    # create a duplicate doc.
    if s.document_id:
        existing = db.query(Document).filter(Document.id == s.document_id).first()
        if existing is None or not data.draft:
            return {"document_id": str(s.document_id), "already_promoted": True}
        doc = existing
        title = doc.title
    else:
        category = None
        cat_slug = data.category_slug
        # Feature journey: a product-scoped chat's spec inherits the product's default feature-spec type
        # when the request doesn't name one, so it opens with the right template (atlas).
        if not cat_slug and getattr(s, "product_id", None):
            from ..models.product import Product
            _p = db.query(Product).filter(Product.id == s.product_id).first()
            if _p is not None and getattr(_p, "default_spec_category", None):
                cat_slug = _p.default_spec_category
        if cat_slug:
            try:
                category = document_categories.resolve(db, s.workspace_id, category=cat_slug)
            except ValueError:
                # A bad EXPLICIT slug is a client error; a stale product DEFAULT just falls back to none.
                if data.category_slug:
                    raise HTTPException(status_code=422, detail="Unknown document type")

        title = (data.title or s.title or "Untitled spec")[:200]
        # File a repo-less (workspace-level) spec into the workspace's 'Drafts' folder so it's organized
        # from creation instead of landing at the Documents root. Repo-bound specs live under their
        # project, so they're left folder-less here. Best-effort.
        # A product-scoped chat (the add-a-feature journey) homes its new spec ON the product + in the
        # product's Documents folder, so every feature spec generated in the Builder is a first-class
        # part of the product (enhance target + product-first grounding). Else a repo-less spec goes to
        # the workspace 'Drafts' folder.
        product = None
        if getattr(s, "product_id", None):
            from ..models.product import Product
            product = db.query(Product).filter(Product.id == s.product_id).first()
        folder_id = None
        if product is not None and product.folder_id:
            folder_id = product.folder_id
        elif s.repository_id is None and s.workspace_id is not None:
            from ..services import spec_folders
            _drafts = spec_folders.ensure_drafts_folder(db, s.workspace_id)
            folder_id = _drafts.id if _drafts else None
        doc = Document(
            repository_id=s.repository_id,
            workspace_id=s.workspace_id,
            product_id=(product.id if product is not None else None),
            folder_id=folder_id,
            title=title,
            author_id=current_user.id,
            authored_by_type=(getattr(current_user, "user_type", "human") or "human"),
            context_type=ContextType.durable_knowledge,
            category_id=category.id if category else None,
        )
        db.add(doc)
        db.flush()
        rev = DocumentRevision(
            document_id=doc.id, revision_number=1, editor_id=current_user.id, title=title,
            content_json={}, content_html="", content_text="", summary="Created from a chat session",
        )
        db.add(rev)
        db.flush()
        doc.current_revision_id = rev.id

        # Attach the conversation to the new spec and link the session both ways.
        s.document_id = doc.id
        db.query(SessionMessage).filter(SessionMessage.session_id == s.id).update(
            {SessionMessage.document_id: doc.id}, synchronize_session=False
        )
        db.commit()

    # Draft-now (/spec command): seed a spec_writer run from the transcript + the extra prompt, so the
    # spec streams in a first draft (same run path as Generate) instead of starting blank.
    if data.draft:
        from ..core.config import settings
        from ..models.agent_trace import AgentRun
        from ..services import agent_dispatcher

        msgs = (db.query(SessionMessage)
                .filter(SessionMessage.session_id == s.id)
                .order_by(SessionMessage.created_at.asc()).all())
        transcript = "\n\n".join(f"{(m.role or 'user').upper()}: {m.content}"
                                 for m in msgs if (m.content or "").strip())
        # Bound the transcript so a long conversation can't overflow the writer's context and come back
        # empty (a blank spec). Keep the most recent turns — usually the refined understanding.
        _BUDGET = 24000
        if len(transcript) > _BUDGET:
            transcript = "…[earlier turns omitted]…\n\n" + transcript[-_BUDGET:]
        # If the assistant already laid out the spec in the conversation, PIN the writer to reproduce
        # that draft (structure + wording) rather than re-deriving a different spec — otherwise the
        # output doesn't match what the user just saw. An explicit instruction (the user asked to
        # change something) overrides this and re-drafts from the conversation as before.
        instruction = (data.instruction or "").strip()
        spec_draft = None if instruction else _latest_spec_draft(msgs)
        if spec_draft:
            spec_draft = spec_draft[:_BUDGET]
            brief = (
                "Below is a draft the assistant produced in this conversation, followed by the FULL "
                "conversation. Use the draft as the primary structure and wording for the part it "
                "covers, but the conversation is the source of truth for the WHOLE intent — "
                "INCORPORATE everything discussed (every feature, topic, and area), not only what the "
                "draft covers, and do NOT drop earlier topics. Preserve the draft's wording where it "
                "applies and expand the spec to cover the rest of the conversation."
            )
            prompt = (f"{brief}\n\n"
                      f"=== ASSISTANT DRAFT (primary structure for the part it covers) ===\n{spec_draft}\n\n"
                      f"=== FULL CONVERSATION (the spec must cover ALL of this) ===\n"
                      f'"""\n{transcript}\n"""')
        else:
            brief = instruction or (
                "Turn the conversation below into a complete, well-structured product specification.")
            prompt = (f"{brief}\n\nUse this conversation as the source material for the spec:\n"
                      f'"""\n{transcript}\n"""')
        # Ground the draft on any attached reference docs (workspace-siblings) — e.g. a file the user
        # uploaded in the chat, so /spec drafts FROM it rather than losing it (atlas #625).
        ref_ids: list[str] = []
        for rid in (data.reference_document_ids or [])[:10]:
            rdoc = db.query(Document).filter(
                Document.id == rid, Document.workspace_id == s.workspace_id).first()
            if rdoc is not None and str(rdoc.id) != str(doc.id):
                ref_ids.append(str(rdoc.id))
        run = AgentRun(
            agent_user_id=current_user.id, agent_name="spec-writer",
            model=settings.SPEC_EXTRACTION_MODEL, repository_id=doc.repository_id,
            workspace_id=doc.workspace_id, runtime="spec_writer",
            engine_input={"document_id": str(doc.id), "prompt": prompt,
                          "reference_document_ids": ref_ids,
                          "skill_slugs": (data.skill_slugs or None),
                          "stage": bool(data.stage),  # "Save as draft" → stage, don't auto-apply to live
                          # A promoted conversation is the source material — always draft a full spec
                          # from it; don't run the ask-first gate (which can return a blank skeleton).
                          "skip_ask_first": True,
                          "model": settings.SPEC_EXTRACTION_MODEL},
            status="running",
        )
        db.add(run); db.commit(); db.refresh(run)
        agent_dispatcher.get_dispatcher().dispatch(str(run.id))
        return {"document_id": str(doc.id), "title": title, "run_id": str(run.id),
                "status": run.status, "stream_url": f"/api/v1/runs/{run.id}/stream", "drafting": True}

    try:  # blank promote — build retrieval chunks for the (blank) spec, best effort
        from ..services import chunking
        chunking.reindex_document(db, doc)
        db.commit()
    except Exception:  # pragma: no cover
        db.rollback()

    return {"document_id": str(doc.id), "title": title}
