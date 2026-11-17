"""Release & issue artifacts API.

Build artifacts (APK/AAB/binaries) attached to a release or an issue, stored via
the FileAsset/FileVersion layer with direct-to-S3 presigned upload/download and
public shareable links. On the local storage driver (dev), presign is unavailable
so uploads/downloads fall back to tokenized API stream routes.
"""

import hashlib
import io
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..core.config import settings
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository, RepositoryVisibility
from ..models.release import Release
from ..models.issue import Issue, Milestone, IssueState
from ..models.file import FileAsset, FileVersion
from ..models.artifact import Artifact, ArtifactFixedIssue, ARTIFACT_KINDS
from ..services.object_store import blob_store, artifact_key, make_s3_blob_store
from ..models.workspace import Workspace
from ..core.crypto import decrypt_secret
from ..services import activity_log
from ..schemas.artifact import (
    ArtifactInitRequest,
    ArtifactInitResponse,
    ArtifactCompleteRequest,
    ArtifactUpdate,
    ArtifactShareRequest,
    ArtifactResponse,
)

router = APIRouter()              # mounted at /repos/{owner}/{repo}
public_router = APIRouter()       # mounted at root (unauthenticated share links)

_AUTO_CHECKSUM_LIMIT = 25 * 1024 * 1024  # bytes — only hash server-side below this


# ── helpers ───────────────────────────────────────────────────────────────

def _get_repo(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


def _resolve_release(repo: Repository, release_id: str, db: Session) -> Release:
    rel = db.query(Release).filter(Release.id == release_id, Release.repository_id == repo.id).first()
    if not rel:
        raise HTTPException(status_code=404, detail="Release not found")
    return rel


def _resolve_issue(repo: Repository, number: int, db: Session) -> Issue:
    iss = db.query(Issue).filter(Issue.number == number, Issue.repository_id == repo.id).first()
    if not iss:
        raise HTTPException(status_code=404, detail="Issue not found")
    return iss


def _resolve_milestone(repo: Repository, milestone_id: str, db: Session) -> Milestone:
    m = db.query(Milestone).filter(Milestone.id == milestone_id, Milestone.repository_id == repo.id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return m


def _owner_ref(artifact: Artifact, db: Session) -> str:
    """Human-readable key segment for the owner (release name / issue number / milestone title)."""
    if artifact.owner_type == "release":
        rel = db.query(Release).filter(Release.id == artifact.owner_id).first()
        return (rel.name if rel else None) or str(artifact.owner_id)
    if artifact.owner_type == "milestone":
        m = db.query(Milestone).filter(Milestone.id == artifact.owner_id).first()
        return (m.title if m else None) or str(artifact.owner_id)
    iss = db.query(Issue).filter(Issue.id == artifact.owner_id).first()
    return str(iss.number) if iss else str(artifact.owner_id)


def _compute_key(owner: str, repo: str, artifact: Artifact, filename: str, db: Session) -> str:
    return artifact_key(
        owner, repo, f"{artifact.owner_type}s", _owner_ref(artifact, db),
        str(artifact.id), 1, filename,
    )


def _current_version(file_asset_id, db: Session) -> Optional[FileVersion]:
    return (
        db.query(FileVersion)
        .filter(FileVersion.file_asset_id == file_asset_id)
        .order_by(FileVersion.version_number.desc())
        .first()
    )


def _fixed_issue_rows(db: Session, artifact_id) -> list[dict]:
    """The issues this artifact shipped as fixed (the snapshot), as ``{number, title, state}``."""
    rows = (
        db.query(Issue)
        .join(ArtifactFixedIssue, ArtifactFixedIssue.issue_id == Issue.id)
        .filter(ArtifactFixedIssue.artifact_id == artifact_id)
        .order_by(Issue.number.asc())
        .all()
    )
    return [{"number": i.number, "title": i.title,
             "state": (i.state.value if hasattr(i.state, "value") else str(i.state))} for i in rows]


def _snapshot_fixed_issues(db: Session, artifact: Artifact) -> None:
    """Record which issues this build shipped as fixed. Milestone build → the milestone's currently-
    closed issues; issue build → its own issue. Idempotent (skips if already snapshotted)."""
    if db.query(ArtifactFixedIssue.id).filter(ArtifactFixedIssue.artifact_id == artifact.id).first():
        return
    if artifact.owner_type == "milestone":
        issue_ids = [r[0] for r in db.query(Issue.id).filter(
            Issue.milestone_id == artifact.owner_id, Issue.state == IssueState.CLOSED).all()]
    elif artifact.owner_type == "issue":
        issue_ids = [artifact.owner_id]
    else:
        issue_ids = []
    for iid in issue_ids:
        db.add(ArtifactFixedIssue(artifact_id=artifact.id, issue_id=iid))


def _serialize(artifact: Artifact, db: Session) -> dict:
    fa = db.query(FileAsset).filter(FileAsset.id == artifact.file_asset_id).first()
    ver = _current_version(artifact.file_asset_id, db)
    uploader = artifact.created_by.username if artifact.created_by else None
    share_path = f"/d/{artifact.share_token}" if artifact.share_token else ""
    fixed = _fixed_issue_rows(db, artifact.id)
    return {
        "id": artifact.id,
        "owner_type": artifact.owner_type,
        "owner_id": artifact.owner_id,
        "name": fa.name if fa else "",
        "kind": artifact.kind,
        "platform": artifact.platform,
        "label": artifact.label,
        "upload_state": artifact.upload_state,
        "size_bytes": ver.size_bytes if ver else None,
        "checksum": (ver.checksum or None) if ver else None,
        "content_type": artifact.content_type,
        "is_public": artifact.is_public,
        "share_url": share_path or None,
        "download_url": share_path,
        "download_count": artifact.download_count,
        "uploaded_by": uploader,
        "created_at": artifact.created_at,
        "fixed_issues": fixed,
        "fixed_count": len(fixed),
    }


def _get_artifact(repo: Repository, artifact_id: str, db: Session) -> Artifact:
    # File artifacts only — a URL build (a preview link, step 4) has no file to upload, share or delete here.
    art = db.query(Artifact).filter(Artifact.id == artifact_id, Artifact.repository_id == repo.id,
                                    Artifact.file_asset_id.isnot(None)).first()
    if not art:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return art


_ws_store_cache: dict = {}  # workspace_id -> (config_fingerprint, BlobStore)


def _store_for(repository: Repository, db: Session):
    """Object store for this repository's artifacts: the workspace's own S3 bucket when fully
    configured, else the central store. Cached per workspace-config so the minio client isn't
    rebuilt every call. Any failure (undecryptable secret, bad config) falls back to central
    rather than breaking uploads/downloads."""
    ws_id = getattr(repository, "workspace_id", None)
    if not ws_id:
        return blob_store
    ws = db.query(Workspace).filter(Workspace.id == ws_id).first()
    if not (ws and ws.s3_endpoint_url and ws.s3_bucket and ws.s3_access_key_id and ws.s3_secret_access_key_enc):
        return blob_store
    fp = (ws.s3_endpoint_url, ws.s3_bucket, ws.s3_access_key_id, ws.s3_secret_access_key_enc, ws.s3_region, ws.s3_use_ssl)
    cached = _ws_store_cache.get(str(ws_id))
    if cached and cached[0] == fp:
        return cached[1]
    secret = decrypt_secret(ws.s3_secret_access_key_enc)
    if not secret:
        return blob_store
    try:
        store = make_s3_blob_store(
            endpoint=ws.s3_endpoint_url, access_key=ws.s3_access_key_id, secret_key=secret,
            bucket=ws.s3_bucket, region=ws.s3_region, use_ssl=ws.s3_use_ssl, ensure_bucket=False,
        )
    except Exception:
        return blob_store
    _ws_store_cache[str(ws_id)] = (fp, store)
    return store


def _init_upload(repo: Repository, owner: str, repo_name: str, owner_type: str, owner_id,
                 data: ArtifactInitRequest, db: Session, user: User) -> ArtifactInitResponse:
    if data.kind not in ARTIFACT_KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {ARTIFACT_KINDS}")

    asset = FileAsset(repository_id=repo.id, folder_id=None, name=data.name, uploader_id=user.id)
    db.add(asset)
    db.flush()

    artifact = Artifact(
        repository_id=repo.id,
        file_asset_id=asset.id,
        owner_type=owner_type,
        owner_id=owner_id,
        kind=data.kind,
        platform=data.platform,
        label=data.label,
        content_type=data.content_type,
        upload_state="pending",
        is_public=False,
        share_token=secrets.token_urlsafe(24),
        download_count=0,
        created_by_id=user.id,
    )
    db.add(artifact)
    db.flush()

    key = _compute_key(owner, repo_name, artifact, data.name, db)
    presigned = _store_for(repo, db).presign_put(key, data.content_type, settings.S3_PRESIGN_UPLOAD_TTL)
    db.commit()

    if presigned:
        return ArtifactInitResponse(
            artifact_id=artifact.id, upload_url=presigned, is_presigned=True,
            storage_key=key, expires_in=settings.S3_PRESIGN_UPLOAD_TTL,
        )
    # Local driver: client PUTs to our API (with auth) instead of S3.
    return ArtifactInitResponse(
        artifact_id=artifact.id,
        upload_url=f"{settings.API_V1_STR}/repos/{owner}/{repo_name}/assets/{artifact.id}/upload-local",
        is_presigned=False, storage_key=key, expires_in=settings.S3_PRESIGN_UPLOAD_TTL,
    )


# ── release & issue: list + init ────────────────────────────────────────────

@router.get("/releases/{release_id}/assets", response_model=list[ArtifactResponse])
async def list_release_assets(owner: str, repo: str, release_id: str,
                              db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    rel = _resolve_release(repository, release_id, db)
    arts = db.query(Artifact).filter(
        Artifact.owner_type == "release", Artifact.owner_id == rel.id,
    ).order_by(Artifact.created_at.desc()).all()
    return [_serialize(a, db) for a in arts]


@router.post("/releases/{release_id}/assets", response_model=ArtifactInitResponse)
async def init_release_asset(owner: str, repo: str, release_id: str, data: ArtifactInitRequest,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    rel = _resolve_release(repository, release_id, db)
    return _init_upload(repository, owner, repo, "release", rel.id, data, db, current_user)


@router.get("/issues/{number}/assets", response_model=list[ArtifactResponse])
async def list_issue_assets(owner: str, repo: str, number: int,
                            db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    iss = _resolve_issue(repository, number, db)
    arts = db.query(Artifact).filter(
        Artifact.owner_type == "issue", Artifact.owner_id == iss.id,
        Artifact.file_asset_id.isnot(None),   # URL builds (a preview) live in the Files card's builds list
    ).order_by(Artifact.created_at.desc()).all()
    return [_serialize(a, db) for a in arts]


@router.post("/issues/{number}/assets", response_model=ArtifactInitResponse)
async def init_issue_asset(owner: str, repo: str, number: int, data: ArtifactInitRequest,
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    iss = _resolve_issue(repository, number, db)
    return _init_upload(repository, owner, repo, "issue", iss.id, data, db, current_user)


# ── milestone: release artifacts against the delivery unit + fixed-issue rollup ──

@router.get("/issues/milestones/{milestone_id}/assets", response_model=list[ArtifactResponse])
async def list_milestone_assets(owner: str, repo: str, milestone_id: str,
                                db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    m = _resolve_milestone(repository, milestone_id, db)
    arts = db.query(Artifact).filter(
        Artifact.owner_type == "milestone", Artifact.owner_id == m.id,
    ).order_by(Artifact.created_at.desc()).all()
    return [_serialize(a, db) for a in arts]


@router.post("/issues/milestones/{milestone_id}/assets", response_model=ArtifactInitResponse)
async def init_milestone_asset(owner: str, repo: str, milestone_id: str, data: ArtifactInitRequest,
                               db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    m = _resolve_milestone(repository, milestone_id, db)
    return _init_upload(repository, owner, repo, "milestone", m.id, data, db, current_user)


@router.get("/issues/milestones/{milestone_id}/rollup")
async def milestone_rollup(owner: str, repo: str, milestone_id: str,
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    """What shipped against this milestone: the released artifacts + the issues attached to it
    (with their state, so closed = fixed). Answers 'which issues were fixed in this build'."""
    repository = _get_repo(owner, repo, db, current_user)
    m = _resolve_milestone(repository, milestone_id, db)
    issues = (
        db.query(Issue).filter(Issue.milestone_id == m.id)
        .order_by(Issue.number.asc()).all()
    )
    arts = db.query(Artifact).filter(
        Artifact.owner_type == "milestone", Artifact.owner_id == m.id,
    ).order_by(Artifact.created_at.desc()).all()
    def _issue_state(i: Issue) -> str:
        return i.state.value if hasattr(i.state, "value") else str(i.state)
    issue_rows = [{"number": i.number, "title": i.title, "state": _issue_state(i)} for i in issues]
    return {
        "milestone": {"id": m.id, "title": m.title,
                      "state": (m.state.value if hasattr(m.state, "value") else str(m.state)),
                      "release_id": m.release_id, "due_date": m.due_date},
        "issue_count": len(issue_rows),
        "fixed_count": sum(1 for i in issue_rows if i["state"] == "closed"),
        "issues": issue_rows,
        "artifacts": [_serialize(a, db) for a in arts],
    }


# ── upload (local fallback), complete, mutate, share, delete ─────────────────

@router.put("/assets/{artifact_id}/upload-local")
async def upload_local(owner: str, repo: str, artifact_id: str, request: Request,
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    """Local-driver upload fallback (no S3 presign). Dev only; reads body into memory."""
    repository = _get_repo(owner, repo, db, current_user)
    artifact = _get_artifact(repository, artifact_id, db)
    fa = db.query(FileAsset).filter(FileAsset.id == artifact.file_asset_id).first()
    key = _compute_key(owner, repo, artifact, fa.name, db)
    body = await request.body()
    _store_for(repository, db).put_bytes(key, body, artifact.content_type)
    return {"ok": True, "size_bytes": len(body)}


@router.post("/assets/{artifact_id}/complete", response_model=ArtifactResponse)
async def complete_asset(owner: str, repo: str, artifact_id: str, data: ArtifactCompleteRequest,
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    artifact = _get_artifact(repository, artifact_id, db)
    fa = db.query(FileAsset).filter(FileAsset.id == artifact.file_asset_id).first()
    key = _compute_key(owner, repo, artifact, fa.name, db)

    store = _store_for(repository, db)
    size = store.size(key)
    if size is None:
        raise HTTPException(status_code=409, detail="Uploaded object not found — upload before completing")

    checksum = data.checksum or ""
    if not checksum and size <= _AUTO_CHECKSUM_LIMIT:
        try:
            checksum = hashlib.sha256(store.get_bytes(key)).hexdigest()
        except Exception:
            checksum = ""

    existing = _current_version(fa.id, db)
    if existing is None:
        version = FileVersion(
            file_asset_id=fa.id, version_number=1, storage_key=key,
            mime_type=artifact.content_type or "application/octet-stream",
            size_bytes=size, checksum=checksum, uploader_id=current_user.id,
        )
        db.add(version)
        db.flush()
        fa.current_version_id = version.id
    else:
        existing.storage_key, existing.size_bytes, existing.checksum = key, size, checksum

    artifact.upload_state = "ready"
    # Snapshot which issues this build ships as fixed (milestone → its closed issues), so one APK
    # records exactly what it contains — captured now so it survives later issue changes.
    _snapshot_fixed_issues(db, artifact)
    # Audit (gpm / MCP): log the artifact attachment. Issue-owned → on the issue's trail;
    # release-owned → repo-scoped.
    _art_issue = (
        db.query(Issue).filter(Issue.id == artifact.owner_id).first()
        if artifact.owner_type == "issue" else None
    )
    activity_log.record_event(
        db, "artifact_added", issue=_art_issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=(fa.name if fa else str(artifact.id)),
        comment=f"{artifact.kind} attached to {artifact.owner_type}",
    )
    db.commit()
    db.refresh(artifact)
    return _serialize(artifact, db)


@router.patch("/assets/{artifact_id}", response_model=ArtifactResponse)
async def update_asset(owner: str, repo: str, artifact_id: str, data: ArtifactUpdate,
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    artifact = _get_artifact(repository, artifact_id, db)
    if data.label is not None:
        artifact.label = data.label
    if data.platform is not None:
        artifact.platform = data.platform
    if data.kind is not None:
        if data.kind not in ARTIFACT_KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {ARTIFACT_KINDS}")
        artifact.kind = data.kind
    db.commit()
    db.refresh(artifact)
    return _serialize(artifact, db)


@router.post("/assets/{artifact_id}/share", response_model=ArtifactResponse)
async def share_asset(owner: str, repo: str, artifact_id: str, data: ArtifactShareRequest,
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    artifact = _get_artifact(repository, artifact_id, db)
    artifact.is_public = data.is_public
    if data.is_public and not artifact.share_token:
        artifact.share_token = secrets.token_urlsafe(24)
    db.commit()
    db.refresh(artifact)
    return _serialize(artifact, db)


@router.delete("/assets/{artifact_id}", status_code=204)
async def delete_asset(owner: str, repo: str, artifact_id: str,
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository = _get_repo(owner, repo, db, current_user)
    artifact = _get_artifact(repository, artifact_id, db)
    ver = _current_version(artifact.file_asset_id, db)
    if ver and ver.storage_key:
        try:
            _store_for(repository, db).delete(ver.storage_key)
        except Exception:
            pass
    fa = db.query(FileAsset).filter(FileAsset.id == artifact.file_asset_id).first()
    db.delete(artifact)
    if fa:
        # Drop the file's pointer to its current version first, then its version rows, then the file. Deleting
        # the file alone made the ORM try to detach each version (file_asset_id = NULL), which the column refuses
        # — the delete was a 500 and nothing could be removed.
        fa.current_version_id = None
        db.flush()
        for v in db.query(FileVersion).filter(FileVersion.file_asset_id == fa.id).all():
            db.delete(v)
        db.delete(fa)
    db.commit()
    return None


# ── public shareable download ───────────────────────────────────────────────

@public_router.get("/d/{share_token}")
async def public_download(share_token: str, db: Session = Depends(get_db)):
    artifact = db.query(Artifact).filter(Artifact.share_token == share_token).first()
    if not artifact or artifact.upload_state != "ready":
        raise HTTPException(status_code=404, detail="Not found")

    repository = db.query(Repository).filter(Repository.id == artifact.repository_id).first()
    repo_is_public = repository and (
        getattr(repository.visibility, "value", repository.visibility) == RepositoryVisibility.PUBLIC.value
    )
    if not (artifact.is_public or repo_is_public):
        raise HTTPException(status_code=404, detail="Not found")  # don't reveal private artifacts

    fa = db.query(FileAsset).filter(FileAsset.id == artifact.file_asset_id).first()
    ver = _current_version(artifact.file_asset_id, db)
    if not ver or not ver.storage_key:
        raise HTTPException(status_code=404, detail="Not found")

    artifact.download_count = (artifact.download_count or 0) + 1
    db.commit()

    download_name = fa.name if fa else "artifact.bin"
    store = _store_for(repository, db) if repository else blob_store
    presigned = store.presign_get(ver.storage_key, settings.S3_PRESIGN_DOWNLOAD_TTL, download_name)
    if presigned:
        return RedirectResponse(url=presigned, status_code=302)

    # Local driver: stream the bytes.
    data = store.get_bytes(ver.storage_key)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=ver.mime_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )
