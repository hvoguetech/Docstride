"""Database configuration and session management."""

from pathlib import Path

from sqlalchemy import create_engine, MetaData, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from .config import settings

# Create database engine
engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,  # Log SQL queries in debug mode
    pool_pre_ping=True,  # Verify connections before use
    pool_recycle=3600,   # Recycle connections every hour
)

# Create session maker
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Create declarative base with custom naming convention
convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s"
}

metadata = MetaData(naming_convention=convention)
Base = declarative_base(metadata=metadata)


def get_db():
    """Dependency to get database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables():
    """Create all tables.

    The SQLAlchemy models are the source of truth for this project's schema; the
    Alembic chain is intentionally not maintained (see provision_schema). create_all
    is idempotent — it only issues CREATE for tables/indexes that do not yet exist and
    never ALTERs an existing table. Importing app.models registers every mapped table
    on Base.metadata before this runs.
    """
    # Some tables declare an ``ltree`` column (groups.path / folders.path), so the
    # extension must exist before create_all emits their DDL or it fails on a fresh DB.
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS ltree"))

    import app.models  # noqa: F401  (populate Base.metadata with every model)

    Base.metadata.create_all(bind=engine)


def apply_manual_sql():
    """Apply the hand-maintained SQL files in sql/manual/*.sql, idempotently.

    create_all only CREATES missing tables — it never ALTERs a table that already
    exists. New *columns* added to pre-existing tables (e.g. documents.readiness,
    agent_runs.dolt_snapshot) therefore live in sql/manual/*.sql as
    ``ALTER TABLE ... ADD COLUMN IF NOT EXISTS`` statements that are safe to re-run on
    every deploy. Files are applied in filename (date-prefix) order. Each file is its
    own transaction so a later file can't roll back an earlier one.
    """
    manual_dir = Path(__file__).resolve().parents[2] / "sql" / "manual"
    if not manual_dir.is_dir():
        return []

    applied = []
    for sql_file in sorted(manual_dir.glob("*.sql")):
        statement = sql_file.read_text()
        if not statement.strip():
            continue
        with engine.begin() as conn:
            conn.execute(text(statement))
        applied.append(sql_file.name)
    return applied


def provision_schema():
    """Provision the full current schema for a deploy, idempotently.

    This is the deploy entrypoint invoked from the Railway startCommand in place of
    ``alembic upgrade head`` (the Alembic chain is out of sync with the models and
    errors). It (1) builds every model table/column via create_all and (2) applies the
    sql/manual/*.sql ALTERs for columns added to pre-existing tables. Safe to run on
    every boot, including against an already-provisioned database.
    """
    create_tables()
    applied = apply_manual_sql()
    print(f"Schema provisioned via create_all; applied manual SQL: {applied}")


def drop_tables():
    """Drop all tables (use with caution)."""
    Base.metadata.drop_all(bind=engine)