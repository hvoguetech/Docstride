#!/usr/bin/env python3
"""Set up a local database from scratch — Alembic is the single source of truth.

This drops and recreates the target database, builds the FULL schema by running
``alembic upgrade head`` (base → head), then seeds. We deliberately do NOT use
``Base.metadata.create_all`` here: create_all and the migrations can drift (create_all
never ALTERs an existing table, and it skips the data seeded by migrations), which is
exactly the divergence this script used to cause. Local should match prod, which also
provisions via Alembic (see provision.py / build.sh).

Usage:
    python setup-db.py          # uses DATABASE_URL (or the config default)
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from app.core.config import settings

    url = make_url(settings.DATABASE_URL)
    target = url.database
    print(f"Setting up database '{target}' (Alembic-only)…")

    # Drop + recreate the database for a guaranteed clean slate. Connect to the maintenance
    # 'postgres' database with AUTOCOMMIT (CREATE/DROP DATABASE can't run in a transaction).
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"
        ), {"d": target})
        c.execute(text(f'DROP DATABASE IF EXISTS "{target}"'))
        c.execute(text(f'CREATE DATABASE "{target}"'))
    admin.dispose()
    print("  Database recreated.")

    # Build the schema via Alembic (runs from the script's directory so alembic.ini resolves).
    here = os.path.dirname(os.path.abspath(__file__))
    print("  Running alembic upgrade head…")
    # Invoke via the current interpreter so it works regardless of whether the venv's
    # bin dir is on PATH (e.g. when run as `.venv/bin/python setup-db.py`).
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, cwd=here)
    print("  Schema built from migrations.")

    # Seed data.
    print("\nSeeding data…")
    from seed import create_seed_data
    create_seed_data()

    print("\nYou can now run the development server:")
    print("  python run-dev.py")


if __name__ == "__main__":
    main()
