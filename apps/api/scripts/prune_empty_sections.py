#!/usr/bin/env python3
"""Prune accumulated empty extraction sections (atlas #263).

Historically ``spec_extraction.persist_extraction`` pruned stale draft ACs across revisions but never
removed the empty ``SpecSection`` rows left behind — so a doc re-extracted many times with drifted
section titles accrues empty sections and "N ACs across M sections" over-counts M. The extraction
path now prunes them on every re-run; this one-off cleans up docs that piled up BEFORE that landed,
WITHOUT re-running the LLM.

Safe + idempotent: only deletes extraction-created sections
(``assigned_agent = 'spec-extraction-agent'``) that have no ACs, no test specs, and no surviving
subsection. Human-authored sections are never touched. Re-running on clean data is a no-op.

Run against prod IN-CONTAINER so the internal DATABASE_URL resolves (``railway run`` injects the
internal URL but executes locally, where it isn't reachable — use ``railway ssh``):

    railway ssh --service api --environment production \
        --project 14f5d98c-5a24-4fd0-aa12-214359362ffd \
        "python scripts/prune_empty_sections.py --doc <document_id> --dry-run"
    # then drop --dry-run to apply

    # or a whole repo / everything:
    #   python scripts/prune_empty_sections.py --repo <repository_id>
    #   python scripts/prune_empty_sections.py --all
"""

import argparse
import sys
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_API_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.models.document import Document, SpecSection, AcceptanceCriterion  # noqa: E402,F401
from app.services import spec_extraction  # noqa: E402


def _target_doc_ids(db, args) -> list[str]:
    if args.doc:
        return [args.doc]
    q = db.query(Document.id)
    if args.repo:
        q = q.filter(Document.repository_id == args.repo)
    return [str(r[0]) for r in q.all()]


def main() -> int:
    ap = argparse.ArgumentParser(description="Prune empty extraction-created spec sections.")
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--doc", help="a single document id")
    scope.add_argument("--repo", help="every document in a repository")
    scope.add_argument("--all", action="store_true", help="every document (careful)")
    ap.add_argument("--dry-run", action="store_true", help="report what would be pruned; write nothing")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        doc_ids = _target_doc_ids(db, args)
        total = 0
        touched = 0
        for did in doc_ids:
            n = spec_extraction.prune_empty_sections(db, did)
            if n:
                touched += 1
                print(f"  {did}: {'would prune' if args.dry_run else 'pruned'} {n} empty section(s)")
            total += n
        verb = "would prune" if args.dry_run else "pruned"
        print(f"{'DRY-RUN: ' if args.dry_run else ''}{verb} {total} section(s) "
              f"across {touched}/{len(doc_ids)} doc(s)")
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
        return 0
    except Exception as e:  # pragma: no cover - operational script
        db.rollback()
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
