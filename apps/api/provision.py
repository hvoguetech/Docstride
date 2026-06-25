#!/usr/bin/env python3
"""Idempotent schema provisioning for deploys.

Wired into the Railway ``deploy.preDeployCommand`` so it runs as a separate one-off
step BEFORE the server container boots — never chained into the startCommand. Chaining
``python -c "...provision_schema()"`` into the start command made the process hang on
interpreter exit and blocked uvicorn from binding the port; running it as a pre-deploy
step keeps boot clean. provision_schema() is idempotent (create_all + ADD COLUMN IF NOT
EXISTS migrations), so this is safe to run on every deploy, including an already-
provisioned database. We dispose the engine and hard-exit to guarantee no lingering
connection-pool state stalls the step.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _seed_enabled():
    """Demo seeding is opt-in via SEED_DEMO_DATA so prod isn't populated by accident."""
    return os.environ.get("SEED_DEMO_DATA", "").strip().lower() in ("1", "true", "yes", "on")


def main():
    from app.core.database import provision_schema, engine

    provision_schema()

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

    engine.dispose()
    print("provision.py: schema provisioning complete")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Hard-exit: skip interpreter shutdown, which previously hung on connection cleanup.
    os._exit(0)
