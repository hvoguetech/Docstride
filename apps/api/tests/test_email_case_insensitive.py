"""Emails are matched without regard to capitalisation: ``Alice@Acme.com`` and ``alice@acme.com`` are
one person. Stored emails are lowercased by the model, every lookup lowercases its input, and the
database refuses a non-lowercase email (migration 0181)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth import oauth
from app.auth.services import AuthService
from app.models.user import User, normalize_email
from app.schemas.auth import UserCreate, UserLogin


def _name():
    return f"e{uuid.uuid4().hex[:10]}"


def test_normalize_email():
    assert normalize_email("  Alice@Acme.COM ") == "alice@acme.com"
    assert normalize_email(None) is None


def test_model_stores_email_lowercased(db):
    u = User(username=_name(), email="  Mixed.Case@Example.COM ", password_hash="x")
    db.add(u)
    db.flush()
    assert u.email == "mixed.case@example.com"


def test_signup_refuses_same_email_in_other_capitalisation(db):
    name = _name()
    AuthService.register_user(db, UserCreate(username=name, email=f"{name}@Example.com",
                                             password="password123"))
    stored = db.query(User).filter(User.username == name).one()
    assert stored.email == f"{name}@example.com"

    with pytest.raises(HTTPException) as e:
        AuthService.register_user(db, UserCreate(username=_name(), email=f"{name.upper()}@EXAMPLE.COM",
                                                 password="password123"))
    assert e.value.status_code == 409 and e.value.detail == "Email already registered"


def test_login_ignores_email_capitalisation(db):
    name = _name()
    AuthService.register_user(db, UserCreate(username=name, email=f"{name}@example.com",
                                             password="password123"))
    tokens = AuthService.login_user(db, UserLogin(email=f"{name.upper()}@Example.Com",
                                                  password="password123"))
    assert tokens.user.username == name


def test_google_sign_in_links_the_existing_account_whatever_the_case(db):
    name = _name()
    AuthService.register_user(db, UserCreate(username=name, email=f"{name}@example.com",
                                             password="password123"))
    user = oauth._get_or_create_user(db, google_id=f"g-{name}", email=f"{name.upper()}@Example.com")
    assert user.username == name and user.google_id == f"g-{name}"
    assert db.query(User).filter(User.email == f"{name}@example.com").count() == 1


def test_database_refuses_a_non_lowercase_email(db):
    # A write that skips the model (raw SQL) can't sneak in a second, differently-cased account.
    sp = db.begin_nested()
    with pytest.raises(IntegrityError, match="ck_users_email_lowercase"):
        db.execute(text("INSERT INTO users (id, username, email, user_type) "
                        "VALUES (gen_random_uuid(), :u, :e, 'human')"),
                   {"u": _name(), "e": "Upper@Example.com"})
    sp.rollback()
