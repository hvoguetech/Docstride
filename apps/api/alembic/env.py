"""Alembic environment configuration."""

from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.types import JSON as GENERIC_JSON
from alembic import context
import sys
import os

# Add the app directory to the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app.core.database import Base
from app.models import User, Repository

# This is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# Other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def get_url():
    """Get database URL from environment or config."""
    from app.core.config import settings
    return settings.DATABASE_URL


def _compare_server_default(
    context, inspected_column, metadata_column,
    inspected_default, metadata_default, rendered_metadata_default,
):
    """Server-default comparison that tolerates plain ``json`` columns.

    Postgres' ``json`` type (unlike ``jsonb``) has no equality operator, so
    Alembic's default comparison — which runs ``SELECT <default>::json = <default>``
    — crashes with "operator does not exist: json = unknown". That aborts both
    ``alembic check`` and ``alembic revision --autogenerate``. For plain ``json``
    columns we return ``False`` (treat the default as unchanged); ``jsonb`` — which
    HAS an equality operator — and every other type fall through to Alembic's normal
    comparison (``None`` = default behavior).
    """
    col_type = metadata_column.type
    if isinstance(col_type, GENERIC_JSON) and not isinstance(col_type, PG_JSONB):
        return False
    return None


# Tables that live in the schema but are intentionally NOT mapped by a SQLAlchemy
# model, so autogenerate/check must ignore them (otherwise every run emits a spurious
# ``drop_table``). ``casbin_rule`` is created + populated by migration 0002 and owned at
# runtime by casbin_sqlalchemy_adapter; ``alembic_version`` is Alembic's own bookkeeping.
_UNMODELED_TABLES = {"casbin_rule", "alembic_version"}

# Indexes created via raw SQL in migrations whose definition (an expression or a
# non-standard opclass) autogenerate cannot round-trip against the ORM metadata, so it
# would forever report them as "removed". They ARE in the schema and are managed by their
# migrations; we exclude them from comparison rather than emit spurious drops.
#   * ix_code_chunks_fts            — GIN over to_tsvector('english', content) (migration 0028)
#   * ix_support_tickets_embedding_hnsw — HNSW (embedding vector_cosine_ops) (migration 0007)
_UNCOMPARABLE_INDEXES = {"ix_code_chunks_fts", "ix_support_tickets_embedding_hnsw"}


def _include_object(obj, name, type_, reflected, compare_to):
    """Exclude runtime-managed tables and raw-SQL indexes from autogenerate/check."""
    if type_ == "table" and name in _UNMODELED_TABLES:
        return False
    if type_ == "index" and name in _UNCOMPARABLE_INDEXES:
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=_compare_server_default,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    configuration = config.get_section(config.config_ini_section)
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=_compare_server_default,
            include_object=_include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()