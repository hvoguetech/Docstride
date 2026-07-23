"""Notes API — lightweight personal notes captured from a conversation (atlas #170).

Mounted at ``/repos/{owner}/{repo}/notes``. Personal by default (author-only read/write);
``is_shared`` exposes a note read-only to the workspace. Free-floating (optional issue/doc/pr
links). Notes never feed agent context — see epic #169 for the promote-to-document path.

Auth uses ``get_current_user_or_api_key`` so the same endpoints serve the web UI (JWT) and the
``create_note`` MCP tool (agent API key) from the Claude Code terminal.
"""

import html

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.note import Note, NOTE_SOURCES
from ..models.document import Document, DocumentRevision, ContextStatus
from ..models.issue import Issue, IssueState, IssuePriority
from ..schemas.note import NoteCreate, NoteUpdate
from ..services import activity_log, chunking, context_taxonomy, document_categories
from ..services.event_bus import event_bus

router = APIRouter()  # mounted at /repos/{owner}/{repo}/notes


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


def _serialize(note: Note, current_user: User) -> dict:
    return {
        "id": str(note.id),
        "repository_id": str(note.repository_id),
        "workspace_id": str(note.workspace_id) if note.workspace_id else None,
        "author_id": str(note.author_id) if note.author_id else None,
        "author_username": note.author.username if note.author else None,
        "is_mine": note.author_id == current_user.id,
        "is_shared": note.is_shared,
        "title": note.title,
        "body": note.body,
        "tags": note.tags or [],
        "source": note.source,
        "issue_number": note.issue_number,
        "doc_id": str(note.doc_id) if note.doc_id else None,
        "pr_url": note.pr_url,
        "created_at": note.created_at.isoformat() if note.created_at else None,
        "updated_at": note.updated_at.isoformat() if note.updated_at else None,
    }


def _get_own_note(note_id: str, repository: Repository, db: Session, current_user: User) -> Note:
    """Fetch a note the current user is allowed to MUTATE (author-only). 404 if missing, 403 if not theirs."""
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.repository_id == repository.id)
        .first()
    )
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    if note.author_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only modify your own notes")
    return note


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_note(
    owner: str,
    repo: str,
    payload: NoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create a note owned by the current user. Personal unless ``is_shared`` is set."""
    repository = _get_repo(owner, repo, db, current_user)
    note = Note(
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        author_id=current_user.id,
        title=payload.title,
        body=payload.body,
        tags=payload.tags or [],
        is_shared=payload.is_shared,
        source=payload.source if payload.source in NOTE_SOURCES else None,
        issue_number=payload.issue_number,
        doc_id=payload.doc_id,
        pr_url=payload.pr_url,
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.get("")
async def list_notes(
    owner: str,
    repo: str,
    q: str = "",
    tag: str = "",
    issue_number: int = 0,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The current user's own notes plus workspace-shared ones, newest-first."""
    repository = _get_repo(owner, repo, db, current_user)
    limit = max(1, min(limit, 100))

    query = db.query(Note).filter(
        Note.repository_id == repository.id,
        or_(Note.author_id == current_user.id, Note.is_shared.is_(True)),
    )
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Note.title.ilike(like), Note.body.ilike(like)))
    if issue_number:
        query = query.filter(Note.issue_number == issue_number)

    rows = query.order_by(Note.created_at.desc()).all()
    # Tag filter in Python for storage portability (JSON column). Fine at personal-note volume;
    # revisit with JSONB containment if notes ever grow large.
    if tag:
        rows = [n for n in rows if tag in (n.tags or [])]
    page = rows[offset:offset + limit]
    return {"items": [_serialize(n, current_user) for n in page], "total": len(rows)}


@router.get("/{note_id}")
async def get_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Read one note — visible if it's yours or shared to the workspace."""
    repository = _get_repo(owner, repo, db, current_user)
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.repository_id == repository.id)
        .first()
    )
    if note is None or (note.author_id != current_user.id and not note.is_shared):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    return _serialize(note, current_user)


@router.patch("/{note_id}")
async def update_note(
    owner: str,
    repo: str,
    note_id: str,
    payload: NoteUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update fields of your own note (only provided fields change)."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(note, field, value)
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Delete your own note."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    db.delete(note)
    db.commit()


@router.post("/{note_id}/share")
async def share_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Share your note with the workspace (read-only for others)."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    note.is_shared = True
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.post("/{note_id}/unshare")
async def unshare_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Make your note private again."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    note.is_shared = False
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


# ── Promote: turn a note (a dead-end scratchpad) into governed knowledge or tracked work ──


def _derive_title(note: Note) -> str:
    """A note's title is optional, but a Document/Issue needs one. Fall back to the first
    non-empty line of the body (stripped of markdown heading markers), then a generic label."""
    if note.title and note.title.strip():
        return note.title.strip()[:255]
    for line in (note.body or "").splitlines():
        candidate = line.strip().lstrip("#").strip()
        if candidate:
            return candidate[:255]
    return "Untitled note"


def _render_note_body(body: str):
    """Build the (content_json, content_html, content_text) triple a DocumentRevision requires
    from a note's plain/markdown body. The body is kept verbatim (no LLM rewrite — see #200
    non-goals): content_text drives retrieval, content_html is a minimal escaped rendering for
    the doc viewer, content_json is a minimal TipTap doc so the editor can open it."""
    text = body or ""
    blocks = []
    html_parts = []
    for para in text.split("\n\n"):
        stripped = para.strip()
        if not stripped:
            continue
        blocks.append({"type": "paragraph", "content": [{"type": "text", "text": stripped}]})
        html_parts.append("<p>" + html.escape(stripped).replace("\n", "<br />") + "</p>")
    if not blocks:
        blocks = [{"type": "paragraph"}]
        html_parts = ["<p></p>"]
    return {"type": "doc", "content": blocks}, "".join(html_parts), text


def _promote_result(note: Note, current_user: User, *, target: str, already_promoted: bool,
                    doc=None, issue=None) -> dict:
    """Uniform promote response: the (updated) note plus a ref to the created/existing target.
    The web reads note.doc_id / note.issue_number to deep-link and refresh its link chips."""
    out = {
        "target": target,
        "already_promoted": already_promoted,
        "note": _serialize(note, current_user),
    }
    if doc is not None:
        out["document"] = {"id": str(doc.id), "title": doc.title}
    if issue is not None:
        out["issue"] = {"id": str(issue.id), "number": issue.number, "title": issue.title}
    return out


def _promote_to_document(note: Note, repository: Repository, db: Session, current_user: User) -> dict:
    # Idempotent: an intact prior promotion returns the existing document (no duplicate).
    if note.doc_id:
        existing = (
            db.query(Document)
            .filter(Document.id == note.doc_id, Document.repository_id == repository.id)
            .first()
        )
        if existing is not None:
            return _promote_result(note, current_user, target="document",
                                   already_promoted=True, doc=existing)
        # The linked doc was deleted (dangling link) — fall through and re-create it.

    # Categorize as a research-note (its internal context_type is retrieval-eligible). If the
    # built-in category isn't present, degrade gracefully to durable_knowledge (also retrieved).
    try:
        category = document_categories.resolve(db, repository.workspace_id, category="research-note")
    except ValueError:
        category = None
    ctype = (category.default_context_type if category is not None
             else context_taxonomy.coerce_type("durable_knowledge"))

    content_json, content_html, content_text = _render_note_body(note.body)
    title = _derive_title(note)
    document = Document(
        repository_id=repository.id,
        workspace_id=None,
        title=title,
        author_id=current_user.id,
        context_type=ctype,
        context_status=ContextStatus.active,  # enters assemble_context immediately
        authored_by_type=getattr(current_user, "user_type", "human") or "human",
        derived_from=[{"type": "note", "id": str(note.id)}],  # provenance lineage
        category_id=category.id if category else None,
        # A promoted finding is meant to persist; don't let the working_state 7-day TTL
        # silently drop it out of retrieval (create_document would default an expiry here).
        expires_at=None,
    )
    db.add(document)
    db.flush()  # get document.id

    try:  # FGA placement: author + repository. No-op while off.
        from ..rbac import fga
        fga.set_document_placement(document.id, current_user.username, repo_id=repository.id)
    except Exception:
        pass

    revision = DocumentRevision(
        document_id=document.id,
        revision_number=1,
        editor_id=current_user.id,
        title=title,
        content_json=content_json,
        content_html=content_html,
        content_text=content_text,
        summary=f"Promoted from note {note.id}",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    chunking.reindex_document(db, document)  # build retrieval chunks so it's assemble-able

    activity_log.record_event(
        db, "document_created", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=document.title, comment="promoted from note",
    )
    note.doc_id = document.id
    db.commit()
    db.refresh(note)
    db.refresh(document)
    return _promote_result(note, current_user, target="document",
                           already_promoted=False, doc=document)


async def _promote_to_issue(note: Note, repository: Repository, db: Session, current_user: User) -> dict:
    # Idempotent: an intact prior promotion returns the existing issue.
    if note.issue_number:
        existing = (
            db.query(Issue)
            .filter(Issue.repository_id == repository.id, Issue.number == note.issue_number)
            .first()
        )
        if existing is not None:
            return _promote_result(note, current_user, target="issue",
                                   already_promoted=True, issue=existing)

    max_number = (
        db.query(Issue.number)
        .filter(Issue.repository_id == repository.id)
        .order_by(Issue.number.desc())
        .first()
    )
    next_number = (max_number[0] if max_number else 0) + 1
    is_agent = getattr(current_user, "user_type", "human") == "agent"
    issue = Issue(
        repository_id=repository.id,
        number=next_number,
        title=_derive_title(note),
        body=note.body or "",
        state=IssueState.OPEN,
        status="open",
        type="task",
        priority=IssuePriority.NORMAL,
        author_id=current_user.id,
        created_via="agent" if is_agent else "human",
    )
    db.add(issue)
    db.flush()
    activity_log.record_event(
        db, "created", issue=issue, actor=current_user.username, actor_id=current_user.id,
    )
    note.issue_number = issue.number
    db.commit()
    db.refresh(note)
    db.refresh(issue)

    # Flow through the same automation as a normal create (routing/labels/notifications).
    # Best-effort — a listener failure must never fail the promote.
    try:
        await event_bus.emit("issue_created", {
            "issue": {
                "id": str(issue.id), "title": issue.title, "number": issue.number,
                "state": issue.state.value if issue.state else "open",
                "priority": issue.priority.value if issue.priority else "normal",
            },
            "actor": {"id": str(current_user.id), "username": current_user.username},
            "repository": {"id": str(repository.id), "name": repository.name},
        })
    except Exception:
        pass
    return _promote_result(note, current_user, target="issue",
                           already_promoted=False, issue=issue)


@router.post("/{note_id}/promote")
async def promote_note(
    owner: str,
    repo: str,
    note_id: str,
    target: str = "document",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Promote a note into durable, retrievable knowledge or tracked work.

    ``target=document`` (default) drafts a governed research-note Document from the note's
    title/body so it ENTERS agent context (``assemble_context``) — unlike the note itself,
    which never feeds retrieval — and back-links it (``note.doc_id``). ``target=issue`` files
    a task from the note (``note.issue_number``).

    Author-only, and agent-invocable: drafting a doc / filing an issue is execution work.
    Approving / verifying / superseding the resulting document stays human-only (those gates
    are unchanged — promote only ever creates a *draft*, ``verified_by_human=False``).
    Idempotent: re-promoting to a target the note already links returns the existing one."""
    if target not in ("document", "issue"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="target must be 'document' or 'issue'",
        )
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    if target == "document":
        return _promote_to_document(note, repository, db, current_user)
    return await _promote_to_issue(note, repository, db, current_user)
