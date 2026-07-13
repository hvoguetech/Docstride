"""Backfill: (re)install the product's must-have skills into every workspace and
regenerate each workspace's skills.tar.gz bundle in its object store.

Run this after the must-have skill set changes so existing workspaces — and the agent
sandboxes that extract the bundle into ~/.claude/skills at boot — pick up the new/updated
skills. Idempotent: unchanged skills are skipped, unchanged bundles are simply rewritten.

Must run WHERE the workspace object stores are reachable. Workspaces that store the
internal MinIO endpoint (bucket.railway.internal) can only be materialized from inside
Railway; run this in the api service's environment (e.g. `railway ssh` / one-off) rather
than from a laptop, unless the workspace uses a publicly reachable endpoint.

Usage (from apps/api):
    python -m scripts.regenerate_skill_bundles            # all workspaces
    python -m scripts.regenerate_skill_bundles --dry-run  # report only, no writes
    python -m scripts.regenerate_skill_bundles --slug my-workspace   # one workspace
"""

from __future__ import annotations

import argparse
import sys

from app.core.database import SessionLocal
from app.models.workspace import Workspace
from app.services import must_have_skills
from app.api.skills import _ws_store, _materialize_bundle


def main() -> int:
    ap = argparse.ArgumentParser(description="Regenerate must-have skill bundles for workspaces.")
    ap.add_argument("--slug", help="Only process this workspace slug (default: all).")
    ap.add_argument("--dry-run", action="store_true",
                    help="Report what would change without installing skills or writing bundles.")
    args = ap.parse_args()

    db = SessionLocal()
    installed = bundled = skipped_no_store = failed = 0
    try:
        q = db.query(Workspace)
        if args.slug:
            q = q.filter(Workspace.slug == args.slug)
        workspaces = q.order_by(Workspace.slug.asc()).all()
        if not workspaces:
            print("No workspaces matched.")
            return 0

        print(f"{len(workspaces)} workspace(s) to process"
              f"{' (dry run)' if args.dry_run else ''}\n")

        for ws in workspaces:
            store = _ws_store(ws)
            store_state = "store: ok" if store is not None else "store: NONE (no S3)"
            if args.dry_run:
                print(f"  • {ws.slug:<28} would install {len(must_have_skills.MUST_HAVE_SKILLS)} "
                      f"skills · {store_state}")
                if store is None:
                    skipped_no_store += 1
                continue

            try:
                summary = must_have_skills.install(db, ws, created_by_id=ws.owner_id)
                installed += 1
                if store is None:
                    skipped_no_store += 1
                    print(f"  • {ws.slug:<28} skills c={summary['created']} u={summary['updated']} "
                          f"· {store_state} → bundle NOT written")
                    continue
                count = _materialize_bundle(ws, db, store)
                bundled += 1
                print(f"  • {ws.slug:<28} skills c={summary['created']} u={summary['updated']} "
                      f"· bundle written ({count} skills)")
            except Exception as e:  # keep going; one bad workspace shouldn't halt the backfill
                failed += 1
                print(f"  • {ws.slug:<28} FAILED: {type(e).__name__}: {str(e)[:180]}",
                      file=sys.stderr)

        print(f"\nDone. installed={installed} bundled={bundled} "
              f"no_store={skipped_no_store} failed={failed}")
        return 1 if failed else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
