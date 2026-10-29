"""Versioned issue files and "built from" provenance (docs/agent-work-journal-plan.md, part I).

An issue file is a file attachment on the issue (its body or one of its comments). Every version of
one logical file shares ``Attachment.asset_id``; the newest version is the file's head, and its
status says whether the file is ``current`` or ``deprecated``. Older versions are ``superseded`` —
kept forever and still downloadable.

- Agents list current files (``list_files``), read them (``read_file`` — every read is logged in
  ``issue_file_reads``), and see what changed since they last looked.
- When an agent links a PR or commit, or marks dev done, ``snapshot`` saves a ``work_inputs`` row:
  which file versions and spec revisions that output was built from.
- Retiring an input (deprecate / restore) is a person's call.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.actors import acts_as_agent, require_human
from ..models.attachment import Attachment
from ..models.issue import Comment, Issue
from ..models.issue_file import IssueFileLook, IssueFileRead, WorkInput
from . import activity_log
from . import attachments as attachments_service

INLINE_MAX_BYTES = 200 * 1024

_TEXT_TYPES = ("application/json", "application/xml", "application/yaml", "application/x-yaml",
               "application/csv", "application/sql", "application/x-ndjson", "application/graphql")
_TEXT_EXTENSIONS = {"txt", "md", "markdown", "json", "jsonl", "ndjson", "csv", "tsv", "xml", "yaml", "yml",
                    "toml", "ini", "sql", "html", "htm", "css", "svg", "graphql", "log", "env", "py", "ts",
                    "tsx", "jsx", "rb", "go", "java", "kt", "rs", "c", "h", "cpp", "swift", "php"}


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _user_ref(db: Session, user_id) -> Optional[dict]:
    if not user_id:
        return None
    from ..models.user import User
    u = db.query(User).filter(User.id == user_id).first()
    return {"username": u.username, "type": getattr(u, "user_type", "human")} if u else None


# ── which attachments are this issue's files ──────────────────────────────────────


def _issue_scope(db: Session, issue: Issue):
    comment_ids = [c for (c,) in db.query(Comment.id).filter(Comment.issue_id == issue.id).all()]
    return or_((Attachment.source_type == "issue_body") & (Attachment.source_id == issue.id),
               (Attachment.source_type == "issue_comment") & (Attachment.source_id.in_(comment_ids or [None])))


def all_versions(db: Session, issue: Issue) -> list[Attachment]:
    """Every file version on the issue, oldest first."""
    return (db.query(Attachment)
            .filter(Attachment.repository_id == issue.repository_id,
                    or_(Attachment.kind.is_(None), Attachment.kind == "file"),
                    Attachment.blob_key.isnot(None), _issue_scope(db, issue))
            .order_by(Attachment.created_at, Attachment.version).all())


def _heads(rows: list[Attachment]) -> dict:
    """asset_id → its newest version."""
    heads: dict = {}
    for a in rows:
        k = a.logical_id
        if k not in heads or (a.version or 1) > (heads[k].version or 1):
            heads[k] = a
    return heads


def current_files(db: Session, issue: Issue) -> list[Attachment]:
    return [h for h in _heads(all_versions(db, issue)).values() if (h.status or "current") == "current"]


def issue_for_attachment(db: Session, att: Attachment) -> Optional[Issue]:
    """The issue an attachment belongs to (via its body or a comment), if any."""
    if att.source_type == "issue_body":
        return db.query(Issue).filter(Issue.id == att.source_id).first()
    if att.source_type == "issue_comment":
        c = db.query(Comment).filter(Comment.id == att.source_id).first()
        return db.query(Issue).filter(Issue.id == c.issue_id).first() if c is not None else None
    return None


def resolve(db: Session, issue: Issue, file_id: str) -> Attachment:
    """A file version on this issue by its id; a logical file id (``asset_id``) resolves to its head."""
    rows = all_versions(db, issue)
    for a in rows:
        if str(a.id) == str(file_id):
            return a
    heads = _heads(rows)
    for k, h in heads.items():
        if str(k) == str(file_id):
            return h
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found on this issue")


def _head_of(db: Session, issue: Issue, att: Attachment) -> Attachment:
    return _heads([a for a in all_versions(db, issue) if a.logical_id == att.logical_id])[att.logical_id]


# ── views ──────────────────────────────────────────────────────────────────────────


def agent_download_path(owner: str, repo: str, att: Attachment) -> str:
    """The Atlas download route — it logs the read, then redirects to storage. Agents always get this
    (never a presigned storage link), so every download they make shows up in "built from"."""
    return f"/api/v1/repos/{owner}/{repo}/attachments/{att.id}/download"


def file_view(db: Session, att: Attachment, owner: str, repo: str, *, latest_version: Optional[int] = None,
              for_agent: bool = False) -> dict:
    out = {
        "id": str(att.id),
        "asset_id": str(att.logical_id),
        "name": att.filename,
        "version": att.version or 1,
        "status": att.status or "current",
        "note": att.note,
        "uploader": _user_ref(db, att.uploader_id),
        "uploaded_at": _iso(att.created_at),
        "size": att.size_bytes,
        "content_type": att.content_type,
        "sha256": att.sha256,
        "url": agent_download_path(owner, repo, att) if for_agent else attachments_service.download_url(owner, repo, att),
    }
    if latest_version is not None:
        out["latest_version"] = latest_version
    if (att.status or "current") == "deprecated":
        out["deprecated_reason"] = att.deprecated_reason
        out["deprecated_by"] = _user_ref(db, att.status_changed_by_id)
        out["deprecated_at"] = _iso(att.status_changed_at)
    return out


def _changes_since(db: Session, rows: list[Attachment], since, owner: str, repo: str, *,
                   for_agent: bool = False) -> tuple[list[dict], Optional[datetime]]:
    """Files and versions uploaded, and files deprecated / restored, after ``since`` (everything when
    ``since`` is None). Returns the changes oldest first and the newest change's time."""
    changes: list[dict] = []
    newest = None
    for a in rows:
        if since is None or (a.created_at and a.created_at > since):
            if (a.version or 1) > 1:
                changes.append({"change": "new_version", "at": _iso(a.created_at), **file_view(db, a, owner, repo, for_agent=for_agent)})
            else:
                changes.append({"change": "new_file", "at": _iso(a.created_at), **file_view(db, a, owner, repo, for_agent=for_agent)})
            newest = max(newest, a.created_at) if newest else a.created_at
        if a.status_changed_at and (since is None or a.status_changed_at > since) and a.status in ("deprecated", "current"):
            # a status change on the head: deprecate, or restore back to current
            changes.append({"change": "deprecated" if a.status == "deprecated" else "restored",
                            "at": _iso(a.status_changed_at), **file_view(db, a, owner, repo, for_agent=for_agent)})
            newest = max(newest, a.status_changed_at) if newest else a.status_changed_at
    changes.sort(key=lambda c: c["at"] or "")
    return changes, newest


def files_changed_since(db: Session, issue: Issue, since, owner: str, repo: str, *,
                        for_agent: bool = False) -> tuple[list[dict], Optional[datetime]]:
    return _changes_since(db, all_versions(db, issue), since, owner, repo, for_agent=for_agent)


def _look(db: Session, issue: Issue, user) -> Optional[IssueFileLook]:
    return db.query(IssueFileLook).filter(IssueFileLook.issue_id == issue.id, IssueFileLook.user_id == user.id).first()


def list_files(db: Session, issue: Issue, user, owner: str, repo: str, *,
               include_history: bool = False, peek: bool = False) -> dict:
    """Current files (newest version of each, not deprecated); with ``include_history`` every version
    with its status. ``changed_since_last_look`` lists versions uploaded and files deprecated or
    restored since the caller last listed the files — then the caller's look position moves (unless
    ``peek``)."""
    rows = all_versions(db, issue)
    heads = _heads(rows)
    latest = {k: (h.version or 1) for k, h in heads.items()}
    if include_history:
        listed = sorted(rows, key=lambda a: (a.filename.lower(), a.version or 1))
    else:
        listed = sorted((h for h in heads.values() if (h.status or "current") == "current"),
                        key=lambda a: a.filename.lower())
    agent = acts_as_agent(user)
    files = [file_view(db, a, owner, repo, latest_version=latest.get(a.logical_id), for_agent=agent) for a in listed]

    look = _look(db, issue, user)
    since = look.seen_at if look is not None else None
    changed, newest = _changes_since(db, rows, since, owner, repo, for_agent=agent) if since is not None else ([], None)
    if not peek:
        mark = newest or since
        if since is None:  # first look: everything so far is "seen"
            stamps = [a.created_at for a in rows if a.created_at] + [a.status_changed_at for a in rows if a.status_changed_at]
            mark = max(stamps) if stamps else _now()
        if mark is not None:
            if look is None:
                db.add(IssueFileLook(issue_id=issue.id, user_id=user.id, seen_at=mark))
            elif mark > look.seen_at:
                look.seen_at = mark
            db.commit()
    return {"issue_number": issue.number, "files": files, "since_last_look": _iso(since),
            "changed_since_last_look": changed}


# ── runs + read log ─────────────────────────────────────────────────────────────────


def current_run_id(db: Session, issue: Issue, user, run_id: Optional[str] = None):
    """The caller's run on this issue: the one they named, else their latest still-running run."""
    from ..models.agent_trace import AgentRun
    if run_id:
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first() if _is_uuid(run_id) else None
        return run.id if run is not None else None
    run = (db.query(AgentRun)
           .filter(AgentRun.issue_id == issue.id, AgentRun.agent_user_id == user.id, AgentRun.status == "running")
           .order_by(AgentRun.started_at.desc()).first())
    return run.id if run is not None else None


def _is_uuid(v) -> bool:
    import uuid
    try:
        uuid.UUID(str(v))
        return True
    except (TypeError, ValueError):
        return False


def log_read(db: Session, issue: Issue, att: Attachment, user, *, run_id: Optional[str] = None,
             via: str = "api") -> IssueFileRead:
    row = IssueFileRead(issue_id=issue.id, attachment_id=att.id, reader_id=user.id,
                        run_id=current_run_id(db, issue, user, run_id), via=via)
    db.add(row)
    return row


def log_download(db: Session, att: Attachment, user) -> None:
    """Agents' downloads of issue files count as reads. Best-effort — never breaks a download."""
    if not acts_as_agent(user):
        return
    try:
        issue = issue_for_attachment(db, att)
        if issue is not None and (att.kind or "file") == "file":
            log_read(db, issue, att, user, via="download")
            db.commit()
    except Exception:  # pragma: no cover - logging must not break the download
        db.rollback()


def _is_text(att: Attachment) -> bool:
    ct = (att.content_type or "").split(";")[0].strip().lower()
    if ct.startswith("text/") or ct in _TEXT_TYPES or ct.endswith("+json") or ct.endswith("+xml"):
        return True
    return attachments_service._ext(att.filename) in _TEXT_EXTENSIONS


def read_file(db: Session, issue: Issue, user, file_id: str, owner: str, repo: str, *,
              run_id: Optional[str] = None) -> dict:
    """A text file's content inline (up to 200 KB), otherwise a download link. Every read is logged."""
    from .object_store import blob_store
    att = resolve(db, issue, file_id)
    head = _head_of(db, issue, att)
    out = file_view(db, att, owner, repo, latest_version=head.version or 1, for_agent=acts_as_agent(user))
    if att.id != head.id:
        out["warning"] = (f"This is v{att.version} of {att.filename}; the latest is v{head.version} "
                          f"({head.status}).")
    elif (att.status or "current") == "deprecated":
        out["warning"] = f"{att.filename} is deprecated: {att.deprecated_reason or 'no reason given'}."
    content = None
    if _is_text(att) and (att.size_bytes or 0) <= INLINE_MAX_BYTES:
        try:
            content = blob_store.get_bytes(att.blob_key).decode("utf-8")
        except Exception:   # undecodable or missing blob → download link
            content = None
    out["inline"] = content is not None
    if content is not None:
        out["content"] = content
    log_read(db, issue, att, user, run_id=run_id, via="api")
    db.commit()
    return out


# ── upload / new version / deprecate / restore ──────────────────────────────────────


def upload(db: Session, repository, issue: Issue, user, *, filename: str, content_type: Optional[str], data: bytes,
           note: Optional[str] = None, mode: Optional[str] = None, replaces: Optional[str] = None,
           owner: str, repo: str) -> dict:
    """Upload a file to the issue. When a current file has the same name and no ``mode`` is given,
    409 with that file so the caller can ask "new version of X" or "keep both". ``mode``:
    new_version (of ``replaces``, else the same-name file) | separate."""
    if mode not in (None, "", "new_version", "separate"):
        raise HTTPException(status_code=422, detail="mode must be new_version or separate")
    if replaces or mode == "new_version":
        target = resolve(db, issue, replaces) if replaces else _same_name(db, issue, filename)
        if target is None:
            raise HTTPException(status_code=404, detail="No file with that name to make a new version of")
        return new_version(db, repository, issue, user, str(target.id), filename=filename,
                           content_type=content_type, data=data, note=note, owner=owner, repo=repo)
    same = _same_name(db, issue, filename)
    if same is not None and mode != "separate":
        raise HTTPException(status_code=409, detail={
            "message": f"{same.filename} is already on this issue — upload it as a new version, or keep both",
            "existing": file_view(db, same, owner, repo)})
    att = attachments_service.create_attachment(db, repository=repository, uploader_id=user.id, filename=filename,
                                                content_type=content_type, data=data, commit=False)
    att.source_type, att.source_id, att.note = "issue_body", issue.id, (note or None)
    att.created_at = _now()   # same clock as the look / status stamps "changed since" compares against
    activity_log.record_event(db, "file_uploaded", issue=issue, actor=user.username, actor_id=user.id,
                              new_value=att.filename, comment=f"Uploaded {att.filename}" + (f" — {note}" if note else ""))
    db.commit()
    db.refresh(att)
    return file_view(db, att, owner, repo, latest_version=1)


def _same_name(db: Session, issue: Issue, filename: str) -> Optional[Attachment]:
    name = (filename or "").strip().replace("/", "_").lower()
    for h in _heads(all_versions(db, issue)).values():
        if h.filename.lower() == name and (h.status or "current") != "superseded":
            return h
    return None


def new_version(db: Session, repository, issue: Issue, user, file_id: str, *, filename: Optional[str],
                content_type: Optional[str], data: bytes, note: Optional[str] = None,
                owner: str, repo: str) -> dict:
    """Upload vN+1 of a file. The previous head becomes ``superseded`` (kept, still downloadable); no
    other file changes."""
    head = _head_of(db, issue, resolve(db, issue, file_id))
    att = attachments_service.create_attachment(db, repository=repository, uploader_id=user.id,
                                                filename=filename or head.filename,
                                                content_type=content_type or head.content_type, data=data,
                                                commit=False)
    att.asset_id = head.logical_id
    att.version = (head.version or 1) + 1
    att.supersedes_id = head.id
    att.created_at = _now()
    att.note = (note or None)
    att.source_type, att.source_id = head.source_type, head.source_id
    att.filename = head.filename   # a file keeps its name across versions
    head.status = "superseded"
    activity_log.record_event(
        db, "file_version_uploaded", issue=issue, actor=user.username, actor_id=user.id,
        old_value=f"v{head.version or 1}", new_value=f"v{att.version}",
        comment=f"Uploaded {att.filename} v{att.version}" + (f" — {note}" if note else ""))
    db.commit()
    db.refresh(att)
    return file_view(db, att, owner, repo, latest_version=att.version)


def set_status(db: Session, issue: Issue, user, file_id: str, *, deprecate: bool, reason: Optional[str],
               owner: str, repo: str) -> dict:
    """Deprecate (with a reason) or restore a file. Retiring an input is a person's call."""
    require_human(user, "Only a person can deprecate or restore an issue file")
    head = _head_of(db, issue, resolve(db, issue, file_id))
    if deprecate:
        if (head.status or "current") == "deprecated":
            raise HTTPException(status_code=409, detail="That file is already deprecated")
        if not (reason or "").strip():
            raise HTTPException(status_code=422, detail="Say why the file is deprecated")
        head.status, head.deprecated_reason = "deprecated", reason.strip()
        event, text = "file_deprecated", f"Deprecated {head.filename} v{head.version or 1} — {reason.strip()}"
    else:
        if (head.status or "current") != "deprecated":
            raise HTTPException(status_code=409, detail="That file isn't deprecated")
        head.status = "current"
        event, text = "file_restored", f"Restored {head.filename} v{head.version or 1}"
    head.status_changed_by_id, head.status_changed_at = user.id, _now()
    activity_log.record_event(db, event, issue=issue, actor=user.username, actor_id=user.id,
                              new_value=head.filename, comment=text)
    db.commit()
    db.refresh(head)
    return file_view(db, head, owner, repo, latest_version=head.version or 1)


def history(db: Session, issue: Issue, file_id: str, owner: str, repo: str) -> dict:
    """Every version of one file, newest first, with who read each."""
    att = resolve(db, issue, file_id)
    rows = [a for a in all_versions(db, issue) if a.logical_id == att.logical_id]
    rows.sort(key=lambda a: a.version or 1, reverse=True)
    latest = rows[0].version or 1
    out = []
    for a in rows:
        reads = (db.query(IssueFileRead).filter(IssueFileRead.attachment_id == a.id)
                 .order_by(IssueFileRead.read_at.desc()).limit(50).all())
        v = file_view(db, a, owner, repo, latest_version=latest)
        v["reads"] = [{"reader": _user_ref(db, r.reader_id), "run_id": str(r.run_id) if r.run_id else None,
                       "via": r.via, "at": _iso(r.read_at)} for r in reads]
        out.append(v)
    return {"asset_id": str(att.logical_id), "name": rows[0].filename, "versions": out}


# ── "built from" snapshots ──────────────────────────────────────────────────────────


def _spec_inputs(db: Session, issue: Issue) -> list[dict]:
    from ..models.document import Document, DocumentRevision
    from ..models.reference import issue_document_table
    from . import revision_diff
    out = []
    rows = db.execute(issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)).fetchall()
    for r in rows:
        doc = db.query(Document).filter(Document.id == r.document_id).first()
        if doc is None:
            continue
        pinned_id = getattr(r, "linked_revision_id", None)
        rev = (db.query(DocumentRevision).filter(DocumentRevision.id == pinned_id).first() if pinned_id else None) \
            or revision_diff.live_revision(db, doc)
        out.append({"document_id": str(doc.id), "title": doc.title,
                    "revision_number": rev.revision_number if rev is not None else None,
                    "pinned": bool(pinned_id)})
    return out


def snapshot(db: Session, issue: Issue, user, *, kind: str, ref: Optional[str] = None,
             url: Optional[str] = None, commit: bool = False) -> Optional[WorkInput]:
    """Save what this output was built from: every file version the agent read on this issue since it
    claimed it (read), every current file it didn't read (not read), and the spec revisions it worked
    against (pinned, else live). Agents only. Re-linking the same PR / commit refreshes its snapshot.
    Best-effort: a failure never breaks the link / hand-off."""
    if not acts_as_agent(user):
        return None
    try:
        rows = all_versions(db, issue)
        by_id = {a.id: a for a in rows}
        rq = db.query(IssueFileRead).filter(IssueFileRead.issue_id == issue.id, IssueFileRead.reader_id == user.id)
        if issue.is_locked and issue.locked_by_id == user.id and issue.locked_at is not None:
            rq = rq.filter(IssueFileRead.read_at >= issue.locked_at)
        read_ids = []
        for r in rq.order_by(IssueFileRead.read_at).all():
            if r.attachment_id in by_id and r.attachment_id not in read_ids:
                read_ids.append(r.attachment_id)
        files = []
        read_assets = set()
        for aid in read_ids:
            a = by_id[aid]
            read_assets.add(a.logical_id)
            files.append({"asset_id": str(a.logical_id), "attachment_id": str(a.id), "name": a.filename,
                          "version": a.version or 1, "read": True})
        for h in current_files(db, issue):
            if h.logical_id not in read_assets:
                files.append({"asset_id": str(h.logical_id), "attachment_id": str(h.id), "name": h.filename,
                              "version": h.version or 1, "read": False})
        specs = _spec_inputs(db, issue)
        run_id = current_run_id(db, issue, user)

        row = None
        if kind in ("pr", "commit") and ref:
            row = (db.query(WorkInput).filter(WorkInput.issue_id == issue.id, WorkInput.output_kind == kind,
                                              WorkInput.output_ref == str(ref)).first())
        if row is None:
            row = WorkInput(issue_id=issue.id, output_kind=kind, output_ref=str(ref) if ref else None)
            db.add(row)
        row.output_url, row.run_id, row.created_by_id = url, run_id, user.id
        row.files, row.specs = files, specs
        if commit:
            db.commit()
        else:
            db.flush()
        return row
    except Exception:  # pragma: no cover - provenance must not break the primary action
        import logging
        logging.getLogger(__name__).warning("work_inputs snapshot failed for issue %s", issue.id, exc_info=True)
        return None


def _staleness(db: Session, issue: Issue, row: WorkInput, heads: dict) -> dict:
    """Which inputs have moved on since the snapshot: newer file versions, deprecated files, newer
    spec revisions."""
    from ..models.document import Document
    from . import revision_diff
    stale = []
    for f in row.files or []:
        head = next((h for k, h in heads.items() if str(k) == f.get("asset_id")), None)
        if head is None:
            continue
        if (head.version or 1) > (f.get("version") or 1):
            stale.append({"type": "file", "name": f.get("name"), "asset_id": f.get("asset_id"),
                          "built_from": f.get("version"), "now": head.version, "read": f.get("read"),
                          "label": f"{f.get('name')} v{f.get('version')} → now v{head.version}"})
        elif (head.status or "current") == "deprecated":
            stale.append({"type": "file", "name": f.get("name"), "asset_id": f.get("asset_id"),
                          "built_from": f.get("version"), "now": head.version, "deprecated": True,
                          "read": f.get("read"), "label": f"{f.get('name')} v{f.get('version')} is now deprecated"})
    for s in row.specs or []:
        doc = db.query(Document).filter(Document.id == s.get("document_id")).first()
        live = revision_diff.live_revision(db, doc) if doc is not None else None
        if live is not None and s.get("revision_number") is not None and live.revision_number > s["revision_number"]:
            stale.append({"type": "spec", "document_id": s.get("document_id"), "title": s.get("title"),
                          "built_from": s["revision_number"], "now": live.revision_number,
                          "label": f"{s.get('title')} v{s['revision_number']} → now v{live.revision_number}"})
    return {"stale": bool(stale), "stale_inputs": stale}


def snapshot_view(db: Session, issue: Issue, row: WorkInput, heads: dict) -> dict:
    return {"id": str(row.id), "output_kind": row.output_kind, "output_ref": row.output_ref,
            "output_url": row.output_url, "run_id": str(row.run_id) if row.run_id else None,
            "created_by": _user_ref(db, row.created_by_id), "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at), "files": row.files or [], "specs": row.specs or [],
            **_staleness(db, issue, row, heads)}


def snapshots(db: Session, issue: Issue) -> list[dict]:
    heads = _heads(all_versions(db, issue))
    rows = (db.query(WorkInput).filter(WorkInput.issue_id == issue.id)
            .order_by(WorkInput.created_at.desc()).all())
    return [snapshot_view(db, issue, r, heads) for r in rows]


def stale_snapshots_for(db: Session, issue: Issue, user) -> list[dict]:
    """The caller's own outputs on this issue that were built from an older input."""
    heads = _heads(all_versions(db, issue))
    rows = (db.query(WorkInput).filter(WorkInput.issue_id == issue.id, WorkInput.created_by_id == user.id)
            .order_by(WorkInput.created_at.desc()).all())
    out = []
    for r in rows:
        v = snapshot_view(db, issue, r, heads)
        if v["stale"]:
            out.append({"id": v["id"], "output_kind": v["output_kind"], "output_ref": v["output_ref"],
                        "stale_inputs": v["stale_inputs"]})
    return out
