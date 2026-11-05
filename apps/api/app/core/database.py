"""Database configuration and session management.

Schema is managed by **Alembic only** (``alembic/versions``). Build a local DB with
``python setup-db.py`` (drops/recreates, then ``alembic upgrade head``); deploys
provision via ``provision.py`` (Railway ``preDeployCommand``). There is intentionally
no ``Base.metadata.create_all`` path — it can't ALTER existing tables and drifts from
the migrations, which is the divergence this module used to cause.
"""

import os
import re

from sqlalchemy import create_engine, event, MetaData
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

# No request waits on a lock for ever. The endpoints are async with a blocking session, so a lock wait
# freezes the worker's event loop; if the request holding the lock needs that loop to finish, the worker
# hangs. A bounded wait turns that into a 409 "try again" (main.py) instead. Writes to one issue take its
# lock off the loop (core/issue_lock.py); this is the backstop for everything else. DB_LOCK_TIMEOUT=0 = off.
_LOCK_TIMEOUT = os.getenv("DB_LOCK_TIMEOUT", "15s").strip()
if engine.dialect.name == "postgresql" and re.fullmatch(r"[1-9]\d*(ms|s|min)?", _LOCK_TIMEOUT):
    @event.listens_for(engine, "connect")
    def _bounded_lock_waits(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute(f"SET lock_timeout = '{_LOCK_TIMEOUT}'")
        cur.close()
        dbapi_conn.commit()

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