"""Provenance / verification accountability (bead 9dn).

Policy:
  * Agents AND humans can verify; verification is an attestation.
  * Multiple verifiers can each attest independently (one row per verifier).
  * Only a HUMAN verification sets Document.verified_by_human (top authority tier);
    agent verifications are recorded but do not.
  * No agent can override another verifier's attestation (revoke is own-only for
    agents; humans, who carry accountability, may revoke any).
  * Retiring a unit (supersede/deprecate) is a human-accountable release action.
"""


def _base(repo, doc):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}"


# ── verify: agents may attest; only humans set the authority flag ─────────────


def test_agent_can_verify_without_setting_human_flag(client, repo, make_spec_doc, agent_user):
    doc = make_spec_doc()
    client.set_user(agent_user)

    resp = client.post(f"{_base(repo, doc)}/verify")
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified_by_human"] is False

    rows = client.get(f"{_base(repo, doc)}/verifications").json()
    assert len(rows) == 1 and rows[0]["verifier_type"] == "agent"


def test_human_verify_sets_human_flag(client, repo, make_spec_doc, owner):
    doc = make_spec_doc()
    client.set_user(owner)
    resp = client.post(f"{_base(repo, doc)}/verify")
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified_by_human"] is True


def test_multiple_verifiers_coexist(client, repo, make_spec_doc, owner, make_user):
    doc = make_spec_doc()
    a1, a2 = make_user(user_type="agent"), make_user(user_type="agent")
    for u in (a1, a2, owner):
        client.set_user(u)
        assert client.post(f"{_base(repo, doc)}/verify").status_code == 200

    client.set_user(owner)
    rows = client.get(f"{_base(repo, doc)}/verifications").json()
    assert len(rows) == 3
    assert sorted(r["verifier_type"] for r in rows) == ["agent", "agent", "human"]


def test_verify_is_idempotent_per_verifier(client, repo, make_spec_doc, agent_user):
    doc = make_spec_doc()
    client.set_user(agent_user)
    client.post(f"{_base(repo, doc)}/verify")
    client.post(f"{_base(repo, doc)}/verify")
    assert len(client.get(f"{_base(repo, doc)}/verifications").json()) == 1


# ── revoke: no agent overrides another verifier ──────────────────────────────


def test_agent_cannot_revoke_another_verifiers_attestation(client, repo, make_spec_doc, owner, agent_user):
    doc = make_spec_doc()
    client.set_user(owner)
    client.post(f"{_base(repo, doc)}/verify")  # human attestation
    client.set_user(agent_user)
    resp = client.delete(f"{_base(repo, doc)}/verify", params={"verifier_id": str(owner.id)})
    assert resp.status_code == 403, resp.text


def test_agent_can_revoke_its_own(client, repo, make_spec_doc, agent_user):
    doc = make_spec_doc()
    client.set_user(agent_user)
    client.post(f"{_base(repo, doc)}/verify")
    resp = client.delete(f"{_base(repo, doc)}/verify")  # own
    assert resp.status_code == 200, resp.text
    assert client.get(f"{_base(repo, doc)}/verifications").json() == []


def test_human_can_revoke_any(client, repo, make_spec_doc, owner, agent_user):
    doc = make_spec_doc()
    client.set_user(agent_user)
    client.post(f"{_base(repo, doc)}/verify")
    client.set_user(owner)
    resp = client.delete(f"{_base(repo, doc)}/verify", params={"verifier_id": str(agent_user.id)})
    assert resp.status_code == 200, resp.text
    assert client.get(f"{_base(repo, doc)}/verifications").json() == []


def test_revoking_last_human_verification_clears_flag(client, repo, make_spec_doc, owner):
    doc = make_spec_doc()
    client.set_user(owner)
    assert client.post(f"{_base(repo, doc)}/verify").json()["verified_by_human"] is True
    resp = client.delete(f"{_base(repo, doc)}/verify")
    assert resp.status_code == 200, resp.text
    assert resp.json()["verified_by_human"] is False


# ── retire: human-accountable ────────────────────────────────────────────────


def test_agent_cannot_supersede_or_deprecate(client, repo, make_spec_doc, agent_user):
    doc, other = make_spec_doc(), make_spec_doc()
    client.set_user(agent_user)
    assert client.post(f"{_base(repo, doc)}/supersede", json={"superseded_id": str(other.id)}).status_code == 403
    assert client.post(f"{_base(repo, doc)}/deprecate", json={}).status_code == 403


def test_human_can_deprecate(client, repo, make_spec_doc, owner):
    doc = make_spec_doc()
    client.set_user(owner)
    resp = client.post(f"{_base(repo, doc)}/deprecate", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["context_status"] == "deprecated"
