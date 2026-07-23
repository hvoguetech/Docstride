"""Adding a workspace member by EMAIL as well as username.

The team UI has one "username or email" box; add_member resolves an EXISTING user by either. Covers
the resolver directly (no Casbin) and the endpoint happy-paths + errors.
"""

from app.api.members import _resolve_member_user


def _members_url(ws):
    return f"/api/v1/workspaces/{ws.slug}/members"


# ── resolver unit tests (pure lookup, no RBAC) ───────────────────────────────

def test_resolve_by_email(db, make_user):
    u = make_user(username="daria")   # email = daria@test.local
    found, ident = _resolve_member_user(db, username=None, email="Daria@Test.Local")  # case-insensitive
    assert found is not None and found.id == u.id
    assert ident == "Daria@Test.Local"


def test_resolve_by_username(db, make_user):
    u = make_user(username="evan")
    found, ident = _resolve_member_user(db, username="evan", email=None)
    assert found is not None and found.id == u.id


def test_resolve_email_typed_into_username_box(db, make_user):
    u = make_user(username="fatima")
    found, _ = _resolve_member_user(db, username="fatima@test.local", email=None)  # '@' → treated as email
    assert found is not None and found.id == u.id


def test_resolve_unknown_returns_none(db, make_user):
    found, ident = _resolve_member_user(db, username=None, email="nobody@nowhere.test")
    assert found is None
    assert ident == "nobody@nowhere.test"


# ── endpoint tests ───────────────────────────────────────────────────────────

def test_add_member_by_email(client, db, support_ws, make_user):
    target = make_user(username="grace")
    r = client.post(_members_url(support_ws), json={"email": target.email, "role": "user"})
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "grace"
    assert r.json()["role"] == "user"


def test_add_member_by_username_still_works(client, db, support_ws, make_user):
    target = make_user(username="heidi")
    r = client.post(_members_url(support_ws), json={"username": "heidi", "role": "user"})
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "heidi"


def test_add_member_email_in_username_field(client, db, support_ws, make_user):
    target = make_user(username="ivan")
    r = client.post(_members_url(support_ws), json={"username": target.email, "role": "user"})
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "ivan"


def test_add_member_unknown_email_404(client, db, support_ws):
    r = client.post(_members_url(support_ws), json={"email": "ghost@nowhere.test", "role": "user"})
    assert r.status_code == 404, r.text
    assert "ghost@nowhere.test" in r.text


def test_add_member_requires_identifier(client, db, support_ws):
    r = client.post(_members_url(support_ws), json={"role": "user"})
    assert r.status_code == 400, r.text
