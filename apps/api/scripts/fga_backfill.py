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

    # team_members → group:<team_id>#member@user:<username> (workspace member groups, #404)
    for tid, uid in db.execute(text("SELECT team_id, user_id FROM team_members")):
        uname = users.get(str(uid))
        if uname:
            tuples.append(fga.Tuple(fga.user_ref(uname), "member", fga.group_ref(tid)))

    # workspace-level homes (docs decoupling #421): document/folder → workspace edge.
    for did, wsid in db.execute(text("SELECT id, workspace_id FROM documents WHERE workspace_id IS NOT NULL")):
        slug = ws_slug.get(str(wsid))
        if slug:
            tuples.append(fga.Tuple(fga.ws(slug), "workspace", fga.doc(did)))
    for fid, wsid in db.execute(text("SELECT id, workspace_id FROM folders WHERE workspace_id IS NOT NULL")):
        slug = ws_slug.get(str(wsid))
        if slug:
            tuples.append(fga.Tuple(fga.ws(slug), "workspace", fga.folder(fid)))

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


def read_current() -> set:
    """Read every tuple currently in the FGA store (paginated) as a set of fga.Tuple."""
    from openfga_sdk import ReadRequestTupleKey

    client = fga.get_client()
    out: set = set()
    token = None
    for _ in range(10000):  # safety bound on pages
        opts = {"page_size": 100}
        if token:
            opts["continuation_token"] = token
        resp = client.read(ReadRequestTupleKey(), options=opts)
        for t in (getattr(resp, "tuples", None) or []):
            k = t.key
            cond = getattr(getattr(k, "condition", None), "name", None)
            out.add(fga.Tuple(k.user, k.relation, k.object, cond))
        token = getattr(resp, "continuation_token", None)
        if not token:
            break
    return out


def _managed(t: fga.Tuple) -> bool:
    """True if this tuple is a DB-mirror category that reconcile may PRUNE when it's not in
    the DB-desired set. FGA-only categories are protected: the humanness seed, agent#owner,
    and public (user:*) / team (group:*) share grants (those have no DB row)."""
    if t.relation in ("human", "shared_workspace", "docs_viewer", "docs_editor"):
        return False    # FGA-only (no DB source yet): seed, workspace-public, doc-space grants
    if t.object.startswith("agent:"):
        return False
    if t.relation in ("shared_viewer", "shared_editor"):
        return t.user.startswith("user:") and t.user != "user:*"
    return True


def reconcile(db, do_apply: bool) -> None:
    """Converge the FGA store to the DB: add missing tuples, and PRUNE managed tuples that no
    longer have DB backing (the drift self-heal — e.g. a revoke whose mirror write failed)."""
    desired = set(collect(db))
    current = read_current()
    adds = [t for t in desired if t not in current]
    prunes = [t for t in current if _managed(t) and t not in desired]
    protected = len([t for t in current if not _managed(t)])
    print(f"desired={len(desired)} current={len(current)} → add {len(adds)}, prune {len(prunes)} "
          f"(protected FGA-only: {protected})")
    for t in prunes[:20]:
        print(f"  PRUNE {t.user} {t.relation} {t.object}")
    if not do_apply:
        print("\n--dry-run: nothing changed")
        return
    if adds:
        apply(adds)
    if prunes:
        from openfga_sdk.client.models import ClientTuple, ClientWriteRequest
        client = fga.get_client()
        deleted = failed = 0
        for t in prunes:
            try:
                client.write(ClientWriteRequest(deletes=[ClientTuple(user=t.user, relation=t.relation, object=t.object)]))
                deleted += 1
            except Exception as exc:
                failed += 1
                print(f"  prune failed: {t.user} {t.relation} {t.object}: {exc}")
        print(f"pruned: {deleted} deleted, {failed} failed")


def main() -> None:
    ap = argparse.ArgumentParser(description="Backfill / reconcile OpenFGA tuples from DB state")
    ap.add_argument("--dry-run", action="store_true", help="print only, change nothing")
    ap.add_argument("--prune", action="store_true",
                    help="RECONCILE: add missing AND delete stale DB-mirror tuples (self-heal drift)")
    args = ap.parse_args()

    if not fga.settings.FGA_STORE_ID:
        sys.exit("error: FGA_STORE_ID not set — run scripts/fga_bootstrap.py and export it first")

    db = SessionLocal()
    try:
        if args.prune:
            reconcile(db, do_apply=not args.dry_run)
            return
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
    apply(tuples)


if __name__ == "__main__":
    main()
