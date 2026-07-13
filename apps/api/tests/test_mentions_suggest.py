"""@mention autosuggest — repo-scoped mentionable-people search (atlas #150).

The notify-on-@ pipeline is tested elsewhere (#149/#154); this covers the new suggest source:
the repo owner is always mentionable, prefix filtering works, and the endpoint is wired. (The
workspace-members branch reads Casbin, which isn't seeded here, so these assert the owner path.)
"""

from app.services import mentions


def test_suggest_includes_owner(db, repo, owner):
    out = mentions.suggest_mentionable(db, repo, q="")
    assert owner.username in [u["username"] for u in out]


def test_suggest_prefix_filters(db, repo, owner):
    hit = mentions.suggest_mentionable(db, repo, q="@" + owner.username[:3])
    assert any(u["username"] == owner.username for u in hit)
    miss = mentions.suggest_mentionable(db, repo, q="zzz-no-such-handle")
    assert miss == []


def test_suggest_shape(db, repo, owner):
    out = mentions.suggest_mentionable(db, repo, q="")
    assert out and set(out[0].keys()) == {"username", "avatar_url", "user_type"}


def test_suggest_endpoint(client, owner, repo):
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q=")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "users" in body
    assert any(u["username"] == owner.username for u in body["users"])
