"""Migration / schema discipline (atlas #348, AC #2).

A CI guard over the COMMITTED migration scripts — needs no DB — that fails on the class of bug that
silently breaks deploys: a migration branch (multiple heads), a duplicate revision id, or an
orphaned down_revision. This is exactly what bit us when two migrations shared revision `0058`;
catching it in CI stops `alembic upgrade head` from failing at deploy time.
"""
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

API_ROOT = Path(__file__).resolve().parents[1]


def _script() -> ScriptDirectory:
    cfg = Config()
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    # from_config raises if two migration files share a revision id (the duplicate-revision bug).
    return ScriptDirectory.from_config(cfg)


def test_exactly_one_alembic_head():
    heads = _script().get_heads()
    assert len(heads) == 1, (
        f"Multiple alembic heads {heads}: a migration branch will break `alembic upgrade head` "
        "at deploy. Merge to a single head (`alembic merge`) or renumber one branch."
    )


def test_migration_chain_walks_to_base():
    # walk_revisions() traverses head → base and raises if any down_revision is missing/orphaned.
    revs = list(_script().walk_revisions())
    assert revs, "no migrations discovered — check script_location"
