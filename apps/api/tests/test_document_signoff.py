"""Routed sign-off (DMS governance approval): route approvers, each signs off; all-approved
locks + attests the doc; a rejection flips it; non-routed users cannot decide."""


def _base(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_full_approval_locks_and_attests(client, owner, repo, make_spec_doc, make_user, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    a, b = make_user(), make_user()

    r = client.post(f"{base}/signoff/request", json={"approver_usernames": [a.username, b.username]})
    assert r.status_code == 200 and r.json()["signoff_status"] == "pending"
    assert r.json()["is_locked"] is False

    # First approver: still pending, not locked.
    client.set_user(a)
    r = client.post(f"{base}/signoff/decision", json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["signoff_status"] == "pending"

    # Second approver: now fully approved → locked + human-attested + signed_off_at set.
    client.set_user(b)
    r = client.post(f"{base}/signoff/decision", json={"decision": "approved", "note": "LGTM"})
    body = r.json()
    assert body["signoff_status"] == "approved"
    assert body["is_locked"] is True
    assert body["verified_by_human"] is True
    assert body["signed_off_at"] is not None


def test_rejection_flips_status_and_does_not_lock(client, owner, repo, make_spec_doc, make_user, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    a, b = make_user(), make_user()
    client.post(f"{base}/signoff/request", json={"approver_usernames": [a.username, b.username]})

    client.set_user(a)
    r = client.post(f"{base}/signoff/decision", json={"decision": "rejected", "note": "needs work"})
    body = r.json()
    assert body["signoff_status"] == "rejected"
    assert body["is_locked"] is False
    assert body["verified_by_human"] is False


def test_non_routed_user_cannot_decide(client, owner, repo, make_spec_doc, make_user, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    a = make_user()
    client.post(f"{base}/signoff/request", json={"approver_usernames": [a.username]})

    stranger = make_user()
    client.set_user(stranger)
    assert client.post(f"{base}/signoff/decision", json={"decision": "approved"}).status_code == 403


def test_cancel_clears_routing(client, owner, repo, make_spec_doc, make_user, db):
    doc = make_spec_doc()
    base = _base(owner, repo, doc)
    a = make_user()
    client.post(f"{base}/signoff/request", json={"approver_usernames": [a.username]})

    r = client.post(f"{base}/signoff/cancel")
    assert r.status_code == 200 and r.json()["signoff_status"] is None
    listed = client.get(f"{base}/signoffs").json()
    assert listed["signoffs"] == [] and listed["signoff_status"] is None
