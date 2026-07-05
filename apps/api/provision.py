#!/usr/bin/env python3
"""Idempotent schema provisioning for deploys — Alembic-driven.

Wired into the Railway ``deploy.preDeployCommand`` so it runs as a one-off step
BEFORE the server container boots. Migrations are managed by **Alembic only**
(``alembic/versions``); there is no more ``create_all`` + ``sql/manual`` path.

Adoption safety: this project's databases were originally provisioned without
Alembic by ``Base.metadata.create_all`` (+ ``sql/manual`` ALTERs/seeds) from the
*current* models. So a legacy DB already has the FULL current schema — it is
effectively AT HEAD — but has no ``alembic_version`` table. Replaying history against
it (stamp baseline, then ``upgrade head``) would re-run every ``create_table`` and
fail immediately with ``DuplicateTable`` (e.g. "relation repository_members already
exists"). The correct adoption is therefore to ``stamp head`` — record every revision
as already applied, emitting NO DDL — after which ``upgrade head`` is a no-op. The
matrix:

  * legacy DB   (full schema, no alembic_version) -> stamp HEAD (already current, no DDL)
  * fresh DB    (no tables)                       -> upgrade from base (full schema)
  * adopted DB  (alembic_version present)         -> upgrade head (pending only)

This assumes a legacy DB is at head (true here: it was create_all'd from the current
models). If a legacy DB could be *behind* head, or if a data-seeding migration was
never applied to it via ``sql/manual``, prefer a one-time human-run ``alembic stamp
head`` after verifying prod state.

We dispose the engine and hard-exit to guarantee no lingering connection-pool
state stalls the step.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# A table that exists in every legacy schema — its presence (with no alembic_version
# table) identifies a create_all-provisioned DB that must be adopted by stamping head.
SENTINEL_TABLE = "workspaces"


def _seed_enabled():
    """Demo seeding is opt-in via SEED_DEMO_DATA so prod isn't populated by accident."""
    return os.environ.get("SEED_DEMO_DATA", "").strip().lower() in ("1", "true", "yes", "on")


def _alembic_config():
    from alembic.config import Config

    return Config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "alembic.ini"))


def _run_migrations():
    from alembic import command
    from sqlalchemy import inspect
    from app.core.database import engine

    insp = inspect(engine)
    has_version = insp.has_table("alembic_version")
    has_schema = insp.has_table(SENTINEL_TABLE)

    cfg = _alembic_config()

    if not has_version and has_schema:
        # Legacy DB: the FULL current schema is already present (create_all'd from the
        # models) but Alembic has never managed it. It is effectively at head, so record
        # every revision as applied WITHOUT emitting DDL. Replaying the historical
        # migrations here would crash on already-existing tables (DuplicateTable).
        print(
            "provision.py: legacy DB detected (schema present, no alembic_version) "
            "— stamping head (schema already current)"
        )
        command.stamp(cfg, "head")

    # Fresh DB: builds the full schema base->head. Legacy/adopted DB: no-op or pending
    # deltas only (the historical revisions are already stamped as applied).
    command.upgrade(cfg, "head")
    print("provision.py: alembic upgrade head complete")


def main():
    _run_migrations()

    if _seed_enabled():
        # seed.py is idempotent — its whole-DB guard (skip if any user exists) means this
        # populates demo data exactly once and is a no-op on every later deploy, even with
        # the flag left on. It catches its own errors and never raises, so a seed hiccup
        # can't fail the deploy.
        print("provision.py: SEED_DEMO_DATA enabled — running demo seed")
        from seed import create_seed_data

        create_seed_data()
    else:
        print("provision.py: SEED_DEMO_DATA not set — skipping demo seed")

    from app.core.database import engine

    engine.dispose()
    print("provision.py: schema provisioning complete")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Hard-exit: skip interpreter shutdown, which previously hung on connection cleanup.
    os._exit(0)
