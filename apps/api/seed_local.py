#!/usr/bin/env python3
"""Seed the LOCAL (single-machine, single-user) edition — epic #429 / atlas #430.

Creates exactly one user + one workspace when the database has none, so a fresh local
install has an owner to sign in as and a workspace to hold work. Idempotent: a no-op once
any user exists (whole-DB guard, like seed.py). Distinct from seed.py — that populates rich
DEMO data; this creates only the minimal singletons the local edition needs.

Credentials come from the environment (SEED_LOCAL_EMAIL / SEED_LOCAL_PASSWORD /
SEED_LOCAL_USERNAME / SEED_LOCAL_WORKSPACE) with local-dev defaults.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "workspace"


def create_local_seed():
    from app.core.database import SessionLocal
    from app.core.security import get_password_hash
    from app.models import User
    from app.models.workspace import Workspace

    email = os.environ.get("SEED_LOCAL_EMAIL", "you@local").strip()
    password = os.environ.get("SEED_LOCAL_PASSWORD", "password123")
    username = os.environ.get("SEED_LOCAL_USERNAME", "").strip() or (email.split("@")[0] or "local")
    ws_name = os.environ.get("SEED_LOCAL_WORKSPACE", "Local Workspace").strip()

    db = SessionLocal()
    try:
        if db.query(User).first():
            print("seed_local.py: a user already exists — skipping (idempotent).")
            return

        user = User(username=username, email=email, password_hash=get_password_hash(password))
        db.add(user)
        db.flush()

        ws = Workspace(name=ws_name, slug=_slugify(ws_name), owner_id=user.id,
                       description="Local single-machine workspace")
        db.add(ws)
        db.flush()
        db.commit()

        # Casbin owner role so the seeded user has full access to their workspace.
        try:
            from app.rbac.enforcer import assign_role
            assign_role(username, "owner", ws.slug)
        except Exception as e:
            print(f"seed_local.py: RBAC role assignment skipped: {e}")

        print("seed_local.py: created the local user + workspace")
        print("-" * 44)
        print(f"  Sign in:   {email} / {password}")
        print(f"  Workspace: {ws.name} ({ws.slug})")
    except Exception as e:  # never fail the container start on a seed hiccup
        print(f"seed_local.py: error: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    create_local_seed()
