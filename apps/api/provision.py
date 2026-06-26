#!/usr/bin/env python3
"""Idempotent schema provisioning for deploys — Alembic-driven.

Wired into the Railway ``deploy.preDeployCommand`` so it runs as a one-off step
BEFORE the server container boots. Migrations are managed by **Alembic only**
(``alembic/versions``); there is no more ``create_all`` + ``sql/manual`` path.

Adoption safety: this project's databases were originally provisioned without
Alembic, so an existing DB has the full schema but no ``alembic_version`` table.
Running ``alembic upgrade head`` from base against such a DB would try to CREATE
tables that already exist and fail. To make the cutover automatic and crash-free,
we detect that case (schema present, no version table) and ``stamp`` the baseline
revision first — recording that the baseline is already applied without emitting
DDL — then upgrade. The matrix:

  * existing DB (has tables, no alembic_version) -> stamp baseline, then upgrade
  * fresh DB    (no tables)                      -> upgrade from base (full schema)
  * adopted DB  (alembic_version present)        -> upgrade head (pending only)

We dispose the engine and hard-exit to guarantee no lingering connection-pool
state stalls the step.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Revision that represents the pre-Alembic ("legacy") schema. Existing DBs are
# stamped here so only later deltas run against them.
BASELINE_REVISION = "0001"
# A table that exists in the baseline schema — its presence (with no
# alembic_version table) identifies a legacy DB that needs stamping.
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
        # Legacy DB: full schema present but never managed by Alembic. Record the
        # baseline as already applied (no DDL), then run later deltas on top.
        print(
            f"provision.py: legacy DB detected (schema present, no alembic_version) "
            f"— stamping baseline {BASELINE_REVISION}"
        )
        command.stamp(cfg, BASELINE_REVISION)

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
