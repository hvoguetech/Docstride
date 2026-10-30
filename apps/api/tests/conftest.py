"""Pytest fixtures for the spec-governance enforcement gate tests (F16).

Isolation model
---------------
Every test runs inside a SQLAlchemy "join an external transaction" sandbox:
a single connection opens one outer transaction, the Session is bound to that
connection, and a SAVEPOINT (``begin_nested``) is (re)opened so the route
handlers' own ``db.commit()`` calls land on the savepoint instead of the real
database. In teardown the outer transaction is rolled back, so NOTHING the tests
write is ever persisted — the tests can be run repeatedly against the live dev
Postgres without polluting it.

This mirrors the verification style used elsewhere in the project (real Postgres,
real models, no mocks of the DB) while staying fully self-cleaning.

The tests need a real Postgres because the models use Postgres-only types
(UUID, ltree, native ENUMs, JSON). The schema is the one ``alembic upgrade head``
builds (see ``setup-db.py``); the dev DB already has it. Point ``DATABASE_URL`` at
any Postgres with that schema to run elsewhere.
"""

from __future__ import annotations  # PEP 604 unions in signatures on Python 3.9

import sys
import uuid
from pathlib import Path

import pytest

# Make ``app`` importable when pytest is invoked from apps/api.
API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from sqlalchemy import event

from app.core.database import engine, Base
from app.core.security import get_password_hash

# The app engine sets echo=settings.DEBUG (True in dev), which floods test output
# with every SQL statement. Silence it for the test session regardless of DEBUG.
engine.echo = False

# Import every model so Base.metadata is fully populated and relationships resolve.
import app.models  # noqa: F401
from app.models.user import User
from app.models.repository import Repository, RepositoryVisibility
from app.models.issue import Issue, IssueState, issue_assignee_table
from app.models.document import (
    Document,
    DocumentRevision,
    SpecSection,
    AcceptanceCriterion,
    ACStatus,
    ACCategory,
)
from app.models.gate import TransitionGate
from app.models.reference import issue_document_table


def _db_reachable() -> bool:
    try:
        conn = engine.connect()
        conn.close()
        return True
    except Exception as exc:  # pragma: no cover - environment guard
        print(f"[tests] database unreachable: {exc}", file=sys.stderr)
        return False


# Skip the whole suite cleanly (rather than erroring) if no Postgres is available.
_DB_OK = _db_reachable()
pytestmark = pytest.mark.skipif(not _DB_OK, reason="Postgres not reachable")


@pytest.fixture(scope="session")
def _connection():
    if not _DB_OK:
        pytest.skip("Postgres not reachable")
    conn = engine.connect()
    yield conn
    conn.close()


@pytest.fixture()
def db(_connection):
    """A Session wrapped in a rolled-back transaction.

    Uses the canonical "join an external transaction" recipe so that route
    handlers calling ``db.commit()`` do not actually persist: each commit ends
    the active SAVEPOINT, and the ``after_transaction_end`` listener immediately
    opens a fresh one. The outer transaction is rolled back at teardown.
    """
    from sqlalchemy.orm import Session as _Session

    trans = _connection.begin()
    session = _Session(bind=_connection, autoflush=False, autocommit=False)
    session.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(sess, transaction):
        if transaction.nested and not transaction._parent.nested:
            sess.begin_nested()

    try:
        yield session
    finally:
        event.remove(session, "after_transaction_end", _restart_savepoint)
        session.close()
        if trans.is_active:
            trans.rollback()


# ── hermetic external services ────────────────────────────────────────────────


class _SharedSession:
    """The test's session, handed to code that opens its own (event outbox, idempotency keys) — its
    close() is a no-op so the sandboxed session stays open; commits land on the test savepoint."""

    def __init__(self, session):
        self._s = session

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._s, name)


@pytest.fixture(autouse=True)
def _orchestration_sessions(request, monkeypatch):
    """The event bus records every event (event_outbox) and Idempotency-Key handling stores responses,
    each in its own session. Point both at the test's rolled-back session; tests without a DB don't
    record events at all (agent-readiness M4)."""
    from app.services import idempotency
    from app.services.event_bus import event_bus
    if "db" in request.fixturenames:
        session = request.getfixturevalue("db")
        monkeypatch.setattr(event_bus, "session_factory", lambda: _SharedSession(session))
        monkeypatch.setattr(idempotency, "session_factory", lambda: _SharedSession(session))
    else:
        monkeypatch.setattr(event_bus, "record_events", False)


@pytest.fixture(autouse=True)
def _onyx_disabled_by_default(monkeypatch):
    """Config now loads the monorepo-root .env (which carries a real ONYX_API_KEY),
    so neutralize Onyx for the suite — tests must not make live KnowledgeHub calls.
    Tests that exercise Onyx opt back in via their own ``onyx_on`` fixture, which
    runs after this autouse one and re-sets the key."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "ONYX_API_KEY", None, raising=False)


# ── object factories ────────────────────────────────────────────────────────


def _uniq(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


@pytest.fixture()
def make_user(db):
    def _make(user_type: str = "human", username: str | None = None) -> User:
        username = username or _uniq("u_")
        user = User(
            username=username[:20],
            email=f"{username}@test.local",
            password_hash=get_password_hash("password123"),
            user_type=user_type,
        )
        db.add(user)
        db.flush()
        return user

    return _make


@pytest.fixture()
def owner(make_user):
    return make_user(user_type="human")


@pytest.fixture()
def agent_user(make_user):
    return make_user(user_type="agent")


@pytest.fixture()
def repo(db, owner):
    repository = Repository(
        owner_id=owner.id,
        name=_uniq("repo_"),
        visibility=RepositoryVisibility.PRIVATE,
    )
    db.add(repository)
    db.flush()
    return repository


@pytest.fixture()
def support_ws(db, owner):
    """A workspace owned by `owner` — so the default client-fixture user is support STAFF."""
    from app.models.workspace import Workspace
    ws = Workspace(name=_uniq("WS "), slug=_uniq("ws-"), owner_id=owner.id)
    db.add(ws)
    db.flush()
    return ws


@pytest.fixture()
def make_issue(db, repo, owner):
    _counter = {"n": 1000}

    def _make(state: IssueState = IssueState.OPEN, external_ref: str | None = None) -> Issue:
        _counter["n"] += 1
        issue = Issue(
            repository_id=repo.id,
            number=_counter["n"],
            title=_uniq("issue "),
            author_id=owner.id,
            state=state,
            external_ref=external_ref,
        )
        db.add(issue)
        db.flush()
        return issue

    return _make


@pytest.fixture()
def make_spec_doc(db, repo, owner):
    """Create a Document with a revision. ``readiness``/``is_locked`` are knobs the
    tests set explicitly."""

    def _make(readiness: str = "draft", is_locked: bool = False) -> Document:
        doc = Document(
            repository_id=repo.id,
            title=_uniq("spec "),
            author_id=owner.id,
            readiness=readiness,
            is_locked=is_locked,
            locked_by_id=owner.id if is_locked else None,
        )
        db.add(doc)
        db.flush()
        rev = DocumentRevision(
            document_id=doc.id,
            revision_number=1,
            editor_id=owner.id,
            title=doc.title,
            content_json={"type": "doc", "content": []},
            content_html="<p></p>",
            content_text="",
        )
        db.add(rev)
        db.flush()
        doc.current_revision_id = rev.id
        db.flush()
        return doc

    return _make


@pytest.fixture()
def link_issue_doc(db):
    def _link(issue: Issue, doc: Document) -> None:
        db.execute(issue_document_table.insert().values(issue_id=issue.id, document_id=doc.id))
        db.flush()

    return _link


@pytest.fixture()
def make_section(db):
    def _make(doc: Document, title: str | None = None) -> SpecSection:
        section = SpecSection(
            document_id=doc.id,
            title=title or _uniq("section "),
            content="body",
            position=0,
        )
        db.add(section)
        db.flush()
        return section

    return _make


@pytest.fixture()
def make_ac(db):
    def _make(
        section: SpecSection,
        status: ACStatus = ACStatus.not_met,
        evidence: str | None = None,
        category: ACCategory = ACCategory.functional,
    ) -> AcceptanceCriterion:
        ac = AcceptanceCriterion(
            section_id=section.id,
            description=_uniq("AC "),
            category=category,
            status=status,
            evidence=evidence,
            position=0,
        )
        db.add(ac)
        db.flush()
        return ac

    return _make


@pytest.fixture()
def assign(db):
    def _assign(issue: Issue, user: User) -> None:
        db.execute(issue_assignee_table.insert().values(issue_id=issue.id, assignee_id=user.id))
        db.flush()

    return _assign


# ── FastAPI test client with DB + auth overridden ───────────────────────────


# Router modules that import ``ensure_repo_access`` as a module-level name. These
# tests target the spec-governance gates, not repo RBAC, so the client fixture
# neutralises the workspace-membership check (it would otherwise 403 an agent that
# isn't the repo owner). repo-scoped auth itself is verified elsewhere.
_ACCESS_PATCH_MODULES = (
    "app.api.issues",
    "app.api.agent",
    "app.api.documents",
    "app.api.beads_api",
    "app.api.tech_stack",
    "app.api.notes",
)


@pytest.fixture()
def client(db, owner, monkeypatch):
    """A TestClient whose ``get_db`` returns the rolled-back test session and whose
    auth dependencies return a configurable current user (default: the repo owner).

    Use ``client.set_user(user)`` to switch the authenticated principal for the
    next request.
    """
    import importlib

    from fastapi.testclient import TestClient

    from app.main import app
    from app.core.database import get_db
    from app.middleware.auth import get_current_user, get_current_user_or_api_key

    state = {"user": owner}

    def _override_get_db():
        try:
            yield db
        finally:
            pass  # session lifecycle owned by the ``db`` fixture

    def _override_current_user():
        return state["user"]

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user
    app.dependency_overrides[get_current_user_or_api_key] = _override_current_user

    for mod_name in _ACCESS_PATCH_MODULES:
        mod = importlib.import_module(mod_name)
        if hasattr(mod, "ensure_repo_access"):
            monkeypatch.setattr(mod, "ensure_repo_access", lambda *a, **k: None)

    test_client = TestClient(app)
    test_client.set_user = lambda u: state.__setitem__("user", u)  # type: ignore[attr-defined]
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()
