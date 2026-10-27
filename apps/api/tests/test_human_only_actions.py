"""A request made with an API key can never perform a human-only action — even when the key was
minted on a person's own account (agent-safety hardening, part B). People do those in the web app.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pathlib
import re

import pytest

from app.core.actors import VIA_API_KEY_ATTR, acts_as_agent, mark_via_api_key, require_human


@pytest.fixture
def via_key(owner):
    """Make the default principal (a human owner) look key-authenticated, as the middleware does."""
    mark_via_api_key(owner)
    yield owner
    if hasattr(owner, VIA_API_KEY_ATTR):
        delattr(owner, VIA_API_KEY_ATTR)


def test_middleware_marks_key_auth(db, owner):
    from types import SimpleNamespace
    from app.core.security import generate_api_key, set_user_api_key
    from app.middleware.auth import get_current_user_or_api_key
    key = generate_api_key()
    set_user_api_key(owner, key)
    db.flush()
    req = SimpleNamespace(path_params={}, headers={}, url=SimpleNamespace(path="/x"), method="GET")
    user = get_current_user_or_api_key(req, token=None, x_api_key=key, db=db)
    assert user.id == owner.id and acts_as_agent(user)
    delattr(user, VIA_API_KEY_ATTR)


def test_human_account_without_key_is_human(owner):
    assert not acts_as_agent(owner)
    require_human(owner)  # no raise


def test_require_human_message_for_key(via_key):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        require_human(via_key, "Approving")
    assert e.value.status_code == 403 and "API keys" in e.value.detail


def test_key_cannot_waive_but_can_mark_met(client, via_key, repo, make_issue, make_spec_doc,
                                           make_section, make_ac, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    ac = make_ac(make_section(doc))
    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/update-ac-status"
    waive = client.post(url, params={"bead_id": str(issue.number)},
                        json={"ac_id": str(ac.id), "status": "waived", "evidence": "n/a"})
    assert waive.status_code == 403
    met = client.post(url, params={"bead_id": str(issue.number)},
                      json={"ac_id": str(ac.id), "status": "met", "evidence": "https://ci.example/1"})
    assert met.status_code == 200, met.text


def test_key_cannot_move_protected_label(client, via_key, db, repo, support_ws, make_spec_doc, monkeypatch):
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)
    repo.workspace_id = support_ws.id
    db.flush()
    doc = make_spec_doc()
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}"
    assert client.put(f"{base}/labels/production", json={"revision_number": 1}).status_code == 403
    assert client.put(f"{base}/labels/dev", json={"revision_number": 1}).status_code == 200


def test_same_person_signed_in_can_move_protected_label(client, owner, db, repo, support_ws,
                                                        make_spec_doc, monkeypatch):
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)
    repo.workspace_id = support_ws.id
    db.flush()
    doc = make_spec_doc()
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}"
    assert client.put(f"{base}/labels/production", json={"revision_number": 1}).status_code == 200


# ── guard: no raw agent checks outside the helpers ────────────────────────────────

# Comparisons about the ACCOUNT (listing/labelling other users, looking up an agent user by
# name) — not about whether the current principal may do a human-only action.
_ALLOWED = {
    "app/core/actors.py",
    "app/services/agent_authz.py",   # is_bound_agent: the key's account binding
    "app/api/members.py",            # target must be an agent account (key rotation)
    "app/api/commands.py",           # look up an agent user by username
    "app/api/activity.py",           # actor_type label for the feed
}
_ALLOWED_LINES = (
    'for r in rows if getattr(r, "user_type", None) != "agent"',        # inbox recipients
    'humans = [u for u in users if getattr(u, "user_type", "human") != "agent"]',
)
_RAW = re.compile(r"""user_type\W{0,20}[!=]=\s*["']agent["']""")


def test_no_raw_agent_checks_outside_helpers():
    root = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for p in (root / "app").rglob("*.py"):
        rel = p.relative_to(root).as_posix()
        if "__pycache__" in rel or rel in _ALLOWED:
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if _RAW.search(line) and not any(a in line for a in _ALLOWED_LINES):
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert not offenders, ("Use app.core.actors.acts_as_agent / require_human for human-only checks "
                           "(API keys must count as agents):\n" + "\n".join(offenders))
