#!/usr/bin/env python3
"""Upgrade auto-seeded `spec.agent` prompt overrides to the current code default.

Context: the `spec.agent` code default was revised so the proposal wrapper uses a FOUR-backtick
fence (nested ```mermaid / ```code fences inside a spec no longer truncate the proposal) and to tell
the model the editor renders mermaid diagrams, tables and callouts. Workspaces/repos with NO published
override already resolve the new default automatically (prompt_registry falls back to code). The only
rows that keep the OLD wording are published `PromptTemplate` rows.

This one-off upgrades ONLY the rows whose `system_text` is byte-identical to the OLD default — i.e.
someone published the seeded default without changing a character, so the row carries no human intent.
Genuinely-edited prompts (any text that differs) are LEFT UNTOUCHED. Re-running is a no-op (upgraded
rows no longer match OLD). The truncation fix itself is in the extractor and needs no data change; this
only propagates the softer capability/whitespace guidance to verbatim-default rows.

Run IN-CONTAINER so DATABASE_URL resolves (see scripts/prune_empty_sections.py for the railway ssh
form):

    python scripts/upgrade_spec_agent_prompt.py --dry-run   # report matches, write nothing
    python scripts/upgrade_spec_agent_prompt.py             # apply
"""

import argparse
import sys
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_API_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.models.prompt_template import PromptTemplate  # noqa: E402
from app.services.prompt_registry import DEFAULTS  # noqa: E402

KEY = "spec.agent"

# The PRE-upgrade code default, verbatim. Rows equal to this were seeded, not authored — safe to bump.
# (Kept as a literal here on purpose: it must match the historical text even after DEFAULTS changes.)
OLD_DEFAULT = (
    "You are a senior spec-refinement assistant. You help the user improve a "
    "software specification: answer questions, suggest improvements, and when asked "
    "to change the spec, rewrite it well (clear, complete, testable). When you "
    "propose a change, output the FULL revised spec inside a single fenced block "
    "```proposed-spec ... ``` and keep your prose reply short. Never invent facts "
    "the user hasn't provided; ask if unsure."
)


def upgrade(db, *, apply: bool) -> list:
    """Find the ACTIVE `spec.agent` overrides whose text is byte-identical to OLD_DEFAULT and (when
    ``apply``) rewrite them to the current code default. Returns the matched rows. Idempotent: once
    upgraded a row no longer matches OLD_DEFAULT. Caller owns the transaction (commit/rollback)."""
    new_default = DEFAULTS[KEY]["system_text"]
    if new_default == OLD_DEFAULT:  # nothing to do — the default never diverged from the seed
        return []
    rows = (
        db.query(PromptTemplate)
        .filter(
            PromptTemplate.key == KEY,
            PromptTemplate.is_active.is_(True),
            PromptTemplate.system_text == OLD_DEFAULT,
        )
        .all()
    )
    if apply:
        for r in rows:
            r.system_text = new_default
        db.flush()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Upgrade verbatim-default spec.agent prompt overrides.")
    ap.add_argument("--dry-run", action="store_true", help="report what would change; write nothing")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        rows = upgrade(db, apply=not args.dry_run)
        verb = "would upgrade" if args.dry_run else "upgraded"
        for r in rows:
            inst = r.repository_id or r.workspace_id or "—"
            print(f"  {verb} {r.scope_type} v{r.version} (scope-id {inst})")
        print(f"{'DRY-RUN: ' if args.dry_run else ''}{verb} {len(rows)} verbatim-default "
              f"'{KEY}' override(s); genuinely-customized prompts left untouched")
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
