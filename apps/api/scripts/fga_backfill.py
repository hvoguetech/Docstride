#!/usr/bin/env python3
"""Backfill OpenFGA tuples from the existing DB state (one-time, after fga_bootstrap.py).

Emits the relationship tuples the ReBAC model needs, derived from:
  * workspaces            → workspace#owner + the humanness-gate seed (workspace#human@user:*)
  * casbin_rule (g rows)  → workspace role grants (user/customer → member)
  * repositories          → repository#workspace + repository#owner
  * repository_members    → repository#confined_member
  * folders               → folder#repository + folder#parent
  * documents             → document#author + placement (folder or repository)
  * document_shares       → shared_viewer / shared_editor on the doc or folder

Idempotent-ish: run against a FRESHLY bootstrapped store. Re-runs tolerate
"already exists" errors per chunk. Groups are NOT backfilled (no teams table yet);
group grants start empty and are adopted incrementally.

Usage:
    export FGA_API_URL=...  FGA_STORE_ID=...  FGA_AUTHORIZATION_MODEL_ID=...
    # export FGA_API_TOKEN=...
    python3 scripts/fga_backfill.py --dry-run     # print counts, write nothing
    python3 scripts/fga_backfill.py
"""

import argparse
import sys
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_API_DIR))

from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.rbac import fga  # noqa: E402

# Casbin team role → FGA workspace relation. user/customer are both "confined" → member.
ROLE_MAP = {"owner": "owner", "admin": "admin", "agent": "agent", "user": "member", "customer": "member"}
CHUNK = 100


def collect(db) -> list[fga.Tuple]:
    tuples: list[fga.Tuple] = []

    users = {str(uid): uname for uid, uname in db.execute(text("SELECT id, username FROM users"))}
    ws_slug = {str(wid): slug for wid, slug in db.execute(text("SELECT id, slug FROM workspaces"))}

    # workspaces: owner grant + humanness-gate seed
    for wid, slug, owner_id in db.execute(text("SELECT id, slug, owner_id FROM workspaces")):
        tuples.append(fga.Tuple(fga.PUBLIC, "human", fga.ws(slug), condition="actor_is_human"))
        owner = users.get(str(owner_id))
        if owner:
            tuples.append(fga.Tuple(fga.user_ref(owner), "owner", fga.ws(slug)))

    # casbin grouping rows → workspace role grants
    for username, role, slug in db.execute(
        text("SELECT v0, v1, v2 FROM casbin_rule WHERE ptype='g' AND v2 IS NOT NULL")
    ):
        rel = ROLE_MAP.get(role)
        if rel and username and slug:
            tuples.append(fga.Tuple(fga.user_ref(username), rel, fga.ws(slug)))

    # repositories: workspace + owner
    for rid, owner_id, wid in db.execute(
        text("SELECT id, owner_id, workspace_id FROM repositories")
    ):
        slug = ws_slug.get(str(wid)) if wid else None
        if slug:
            tuples.append(fga.Tuple(fga.ws(slug), "workspace", fga.repo(rid)))
        owner = users.get(str(owner_id))
        if owner:
            tuples.append(fga.Tuple(fga.user_ref(owner), "owner", fga.repo(rid)))

    # repository_members → confined_member
    for rid, uid in db.execute(text("SELECT repository_id, user_id FROM repository_members")):
        uname = users.get(str(uid))
        if uname:
            tuples.append(fga.Tuple(fga.user_ref(uname), "confined_member", fga.repo(rid)))

    # folders → repository + parent
    for fid, rid, parent_id in db.execute(
        text("SELECT id, repository_id, parent_id FROM folders")
    ):
        if rid:
            tuples.append(fga.Tuple(fga.repo(rid), "repository", fga.folder(fid)))
        if parent_id:
            tuples.append(fga.Tuple(fga.folder(parent_id), "parent", fga.folder(fid)))

    # documents → author + placement
    for did, author_id, folder_id, rid in db.execute(
        text("SELECT id, author_id, folder_id, repository_id FROM documents")
    ):
        author = users.get(str(author_id))
        if author:
            tuples.append(fga.Tuple(fga.user_ref(author), "author", fga.doc(did)))
        if folder_id:
            tuples.append(fga.Tuple(fga.folder(folder_id), "folder", fga.doc(did)))
        elif rid:
            tuples.append(fga.Tuple(fga.repo(rid), "repository", fga.doc(did)))

    # document_shares → shared_viewer / shared_editor on the doc or folder
    for did, fid, uid, role in db.execute(
        text("SELECT document_id, folder_id, user_id, role FROM document_shares")
    ):
        uname = users.get(str(uid))
        if not uname or role not in ("viewer", "editor"):
            continue
        rel = f"shared_{role}"
        target = fga.doc(did) if did else (fga.folder(fid) if fid else None)
        if target:
            tuples.append(fga.Tuple(fga.user_ref(uname), rel, target))

    # Dedup — the same edge can be emitted by two sources (e.g. workspace owner from the
    # workspaces table AND from the casbin 'owner' role grant). OpenFGA rejects duplicate
    # tuples within one write batch, so collapse them here (Tuple is a frozen dataclass).
    seen, deduped = set(), []
    for t in tuples:
        if t not in seen:
            seen.add(t)
            deduped.append(t)
    return deduped


def apply(tuples: list[fga.Tuple]) -> None:
    """Write tuples in chunks via the SDK, tolerating already-exists on re-runs."""
    from openfga_sdk import RelationshipCondition
    from openfga_sdk.client.models import ClientTuple, ClientWriteRequest

    client = fga.get_client()
    written = present = failed = 0

    def _ct(t: fga.Tuple):
        kw = dict(user=t.user, relation=t.relation, object=t.object)
        if t.condition:
            kw["condition"] = RelationshipCondition(name=t.condition)
        return ClientTuple(**kw)

    def _is_dup(exc) -> bool:
        s = str(exc).lower()
        return "duplicate" in s or "already" in s

    for i in range(0, len(tuples), CHUNK):
        chunk = tuples[i : i + CHUNK]
        try:
            client.write(ClientWriteRequest(writes=[_ct(t) for t in chunk]))
            written += len(chunk)
        except Exception:
            # Chunk failed (usually a tuple already present, which is transactional-fatal).
            # Retry per-tuple so re-runs are idempotent AND new tuples still land.
            for t in chunk:
                try:
                    client.write(ClientWriteRequest(writes=[_ct(t)]))
                    written += 1
                except Exception as exc:
                    if _is_dup(exc):
                        present += 1
                    else:
                        failed += 1
                        print(f"  failed: {t.user} {t.relation} {t.object}: {exc}")
    print(f"done: {written} written, {present} already-present, {failed} failed")


def main() -> None:
    ap = argparse.ArgumentParser(description="Backfill OpenFGA tuples from DB state")
    ap.add_argument("--dry-run", action="store_true", help="print counts, write nothing")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        tuples = collect(db)
    finally:
        db.close()

    by_rel: dict[str, int] = {}
    for t in tuples:
        by_rel[t.relation] = by_rel.get(t.relation, 0) + 1
    print(f"collected {len(tuples)} tuples:")
    for rel in sorted(by_rel):
        print(f"  {rel:16} {by_rel[rel]}")

    if args.dry_run:
        print("\n--dry-run: nothing written")
        return
    if not fga.settings.FGA_STORE_ID:
        sys.exit("error: FGA_STORE_ID not set — run scripts/fga_bootstrap.py and export it first")
    apply(tuples)


if __name__ == "__main__":
    main()
