"""Builds and reports with provenance (docs/agent-loop-plan.md, step 4).

``record`` registers an output of a round on an issue — an uploaded file (an APK, a test report, a
screenshot, a log; uploaded first with ``attach_artifact``) or a URL (a preview deployment) — with where it
came from: the round and phase, what it was built from (the commit handed to the phase unless given, a PR,
the issue's inputs snapshot), who produced it, the run, a build number (next per kind on the issue) and
sha256. A newer build of the same kind supersedes the previous one. ``read`` logs who fetched it
(``artifact_reads``), like issue file reads. Checks (step 3) point at a build by ``target.artifact_id``,
so each build shows what tested it.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.artifact import Artifact, ArtifactRead

_SLUG = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
KIND_LABELS = {"apk": "APK", "aab": "AAB", "ipa": "IPA", "image": "Image", "preview_url": "Preview",
               "test_report": "Test report", "screenshot": "Screenshot", "log": "Log", "binary": "Binary",
               "archive": "Archive", "other": "File"}


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, (kind or "file").replace("_", " ").capitalize())


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _ref(u) -> Optional[dict]:
    return {"id": str(u.id), "username": u.username, "type": "agent" if is_agent_account(u) else "human"} if u else None


def _uuid(v, what: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"'{v}' isn't an {what}")


# Build numbers name built binaries; a preview link or a report is named by its kind (and round).
NUMBERED_KINDS = ("apk", "aab", "ipa", "image", "binary", "archive", "other")


def build_text(a: Artifact) -> str:
    """'APK build #2' for a binary; 'Test report (round 2)' / 'Preview (round 2)' otherwise."""
    if a.kind in NUMBERED_KINDS and a.build_number:
        return f"{kind_label(a.kind)} build #{a.build_number}"
    rnd = a.round.number if getattr(a, "round", None) is not None else None
    return f"{kind_label(a.kind)} (round {rnd})" if rnd else kind_label(a.kind)


def builds_of(db: Session, issue):
    """The issue's builds and reports — artifacts recorded with provenance, newest first."""
    return (db.query(Artifact).filter(Artifact.owner_type == "issue", Artifact.owner_id == issue.id,
                                      (Artifact.round_id.isnot(None)) | (Artifact.build_number.isnot(None)))
            .order_by(Artifact.created_at.desc()).all())


def get_build(db: Session, issue, artifact_id) -> Artifact:
    a = db.get(Artifact, _uuid(artifact_id, "artifact id"))
    if a is None or a.owner_type != "issue" or a.owner_id != issue.id:
        raise HTTPException(status_code=404, detail=f"No build or report {artifact_id} on #{issue.number}")
    return a


def record(db: Session, issue, repository, actor, *, kind: str, url: Optional[str] = None,
           artifact_id: Optional[str] = None, commit: Optional[str] = None, pr: Optional[int] = None,
           build_number: Optional[int] = None, label: Optional[str] = None, sha256: Optional[str] = None,
           run_id: Optional[str] = None) -> Artifact:
    """Register a build or report for the issue's open round. The caller commits and emits events."""
    from . import activity_log, rounds
    from .checks import _uuid as _maybe_uuid
    kind = (kind or "").strip().lower()
    if not _SLUG.match(kind):
        raise HTTPException(status_code=422, detail="kind is a short slug, e.g. apk, ipa, image, preview_url, test_report")
    if bool(url) == bool(artifact_id):
        raise HTTPException(status_code=422, detail="Give either the uploaded artifact_id (attach_artifact first) or a url")
    if sha256 and not _SHA.match(sha256.lower()):
        raise HTTPException(status_code=422, detail="sha256 is 64 hex characters")
    if url:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.netloc:
            raise HTTPException(status_code=422, detail="url must be an http(s) link")
        a = Artifact(repository_id=repository.id, file_asset_id=None, owner_type="issue", owner_id=issue.id,
                     kind=kind, label=(label or u.netloc + (u.path if u.path not in ("", "/") else ""))[:255],
                     upload_state="ready", url=url, created_by_id=actor.id)
        db.add(a)
    else:
        a = db.get(Artifact, _uuid(artifact_id, "artifact id"))
        if a is None or a.repository_id != repository.id or a.owner_type != "issue" or a.owner_id != issue.id:
            raise HTTPException(status_code=404, detail=f"No uploaded artifact {artifact_id} on #{issue.number} — attach_artifact to the issue first")
        if a.upload_state != "ready":
            raise HTTPException(status_code=409, detail="That upload isn't complete yet")
        a.kind = kind
        if label:
            a.label = label[:255]
    rnd = rounds.current_round(db, issue)
    phase_key = None
    handed_commit = None
    if rnd is not None:
        h = rounds.open_handoff(db, rnd)
        if h is not None and h.status == "claimed" and h.claimed_by_id == actor.id:
            phase_key = h.phase_key
            handed_commit = (h.about or {}).get("commit")
        if phase_key is None:
            phase_key = next((p["key"] for p in rnd.phases if (p.get("produces") or {}).get("artifact") == kind), None)
    if build_number is None:
        prev = [x.build_number for x in builds_of(db, issue) if x.kind == kind and x.build_number]
        build_number = (max(prev) if prev else 0) + 1
    built_from = {k: v for k, v in {"commit": (commit or handed_commit or "").strip() or None, "pr": pr or None}.items() if v}
    run_default = None
    try:   # the inputs this was built from: the issue's current file versions + specs, as for a PR / hand-off
        from . import issue_files
        files = [{"asset_id": str(h.logical_id), "name": h.filename, "version": h.version or 1}
                 for h in issue_files.current_files(db, issue)]
        specs = issue_files._spec_inputs(db, issue)
        if files or specs:
            built_from["inputs"] = {"files": files, "specs": specs}
        rid = issue_files.current_run_id(db, issue, actor)
        run_default = _maybe_uuid(rid) if isinstance(rid, str) else rid
    except Exception:  # pragma: no cover - provenance is best-effort
        pass
    if not sha256 and a.file_asset_id:
        from ..models.file import FileVersion
        ver = (db.query(FileVersion).filter(FileVersion.file_asset_id == a.file_asset_id)
               .order_by(FileVersion.version_number.desc()).first())
        cs = (getattr(ver, "checksum", None) or "").lower() if ver is not None else ""
        sha256 = cs if _SHA.match(cs) else None
    a.round_id = rnd.id if rnd is not None else None
    a.phase_key = phase_key
    a.built_from = built_from or None
    a.produced_by_id = actor.id
    a.run_id = _maybe_uuid(run_id) if run_id else run_default
    a.build_number = build_number
    a.status = "ready"
    a.sha256 = sha256.lower() if sha256 else None
    db.flush()
    for old in builds_of(db, issue):
        if old.id != a.id and old.kind == kind and old.status == "ready":
            old.status = "superseded"
    on = built_from.get("commit")
    activity_log.record_event(db, "artifact_recorded", issue=issue, actor=actor.username, actor_id=actor.id,
                              new_value=f"{kind_label(kind)} #{build_number}",
                              comment=f"{kind_label(kind)} build #{build_number}" + (f" from {on[:7]}" if on else ""))
    rounds._queue(db, "artifact_ready", artifact_id=a.id)
    return a


def _checks_on(db: Session, issue, a: Artifact) -> list:
    from ..models.check import Check
    from .checks import kind_label as check_label
    rows = (db.query(Check).filter(Check.issue_id == issue.id, Check.target["artifact_id"].astext == str(a.id))
            .order_by(Check.created_at.desc()).all())
    seen, out = set(), []
    for c in rows:   # the latest result per check kind
        if c.kind in seen:
            continue
        seen.add(c.kind)
        out.append({"id": str(c.id), "kind": c.kind, "kind_label": check_label(c.kind), "status": c.status,
                    "by": c.run_by.username if c.run_by else None, "at": _iso(c.created_at)})
    return out


def build_dict(db: Session, issue, a: Artifact, *, owner: Optional[str] = None, repo: Optional[str] = None) -> dict:
    from ..models.file import FileAsset, FileVersion
    fa = db.get(FileAsset, a.file_asset_id) if a.file_asset_id else None
    ver = (db.query(FileVersion).filter(FileVersion.file_asset_id == a.file_asset_id)
           .order_by(FileVersion.version_number.desc()).first()) if a.file_asset_id else None
    readers = []
    for r in db.query(ArtifactRead).filter(ArtifactRead.artifact_id == a.id).order_by(ArtifactRead.read_at).all():
        if r.user is not None and r.user.username not in readers and r.user_id != a.produced_by_id:
            readers.append(r.user.username)
    bf = a.built_from or {}
    return {"id": str(a.id), "kind": a.kind, "kind_label": kind_label(a.kind),
            "name": (fa.name if fa else None) or a.label or a.url, "label": a.label, "url": a.url,
            "is_file": a.file_asset_id is not None, "size_bytes": getattr(ver, "size_bytes", None) if ver else None,
            "build_number": a.build_number, "round": a.round.number if a.round is not None else None,
            "phase": a.phase_key, "status": a.status,
            "built_from": {"commit": bf.get("commit"), "pr": bf.get("pr"),
                           "inputs": {"files": len((bf.get("inputs") or {}).get("files") or []),
                                      "specs": len((bf.get("inputs") or {}).get("specs") or [])} if bf.get("inputs") else None},
            "produced_by": _ref(a.produced_by or a.created_by), "sha256": a.sha256, "read_by": readers,
            "checks": _checks_on(db, issue, a), "created_at": _iso(a.created_at),
            "download_path": (f"/repos/{owner}/{repo}/issues/{issue.number}/builds/{a.id}/file"
                              if owner and repo and a.file_asset_id else None)}


# Asking for a build and then fetching its file is one read, not two.
READ_WINDOW = timedelta(minutes=2)


def read(db: Session, issue, a: Artifact, user) -> None:
    """Log that ``user`` fetched this build — once per fetch, folding a detail-then-file pair into one."""
    since = datetime.now(timezone.utc) - READ_WINDOW
    recent = (db.query(ArtifactRead.id).filter(ArtifactRead.artifact_id == a.id, ArtifactRead.user_id == user.id,
                                                ArtifactRead.read_at >= since).first())
    if recent is None:
        db.add(ArtifactRead(artifact_id=a.id, issue_id=issue.id, user_id=user.id))
