"""Claim hygiene (agent-safety hardening C): abandoned locks are freed by the reaper, agents can
release and list their own claims, and the ready queue only offers claimable work.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.agent_trace import AgentRun
from app.tasks.run_reaper import release_abandoned_locks


def _ago(secs):
    return datetime.now(timezone.utc) - timedelta(seconds=secs)


def _claim(db, issue, user, *, reason=None, locked_secs_ago=60):
    issue.is_locked = True
    issue.locked_by_id = user.id
    issue.locked_at = _ago(locked_secs_ago)
    issue.lock_reason = reason or f"Claimed by {user.username}"
    issue.status = "in_progress"
    db.flush()


def _run(db, issue, user, *, status="stale", last_seen_secs_ago=3600):
    r = AgentRun(agent_name="agent-x", status=status, issue_id=issue.id, agent_user_id=user.id,
                 last_seen=_ago(last_seen_secs_ago))
    db.add(r)
    db.flush()
    return r


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


# ── reaper ──────────────────────────────────────────────────────────────────────

def test_reaper_frees_lock_of_silent_run(db, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    _run(db, issue, agent_user, last_seen_secs_ago=3600)
    freed = release_abandoned_locks(db, grace_secs=900)
    assert str(issue.id) in freed
    db.refresh(issue)
    assert issue.is_locked is False and issue.locked_by_id is None and issue.status == "open"


def test_reaper_waits_for_grace(db, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    _run(db, issue, agent_user, last_seen_secs_ago=400)      # stale, but inside the grace period
    assert release_abandoned_locks(db, grace_secs=900) == []
    db.refresh(issue)
    assert issue.is_locked is True


def test_reaper_never_frees_another_principals_lock(db, make_issue, agent_user, make_user):
    issue = make_issue()
    other = make_user()
    _claim(db, issue, other)                                  # someone else holds it now
    _run(db, issue, agent_user, last_seen_secs_ago=3600)      # the dead run was agent_user's
    assert release_abandoned_locks(db, grace_secs=900, orphan_secs=10**9) == []
    db.refresh(issue)
    assert issue.locked_by_id == other.id


def test_reaper_keeps_lock_when_agent_has_a_live_run(db, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    _run(db, issue, agent_user, last_seen_secs_ago=3600)
    _run(db, issue, agent_user, status="running", last_seen_secs_ago=5)   # resumed in a new session
    assert release_abandoned_locks(db, grace_secs=900) == []


def test_orphan_claim_lock_freed_but_manual_lock_kept(db, make_issue, agent_user, owner):
    claimed = make_issue()
    _claim(db, claimed, agent_user, locked_secs_ago=2 * 86400)
    manual = make_issue()
    _claim(db, manual, owner, reason="Working on it", locked_secs_ago=2 * 86400)
    freed = release_abandoned_locks(db, grace_secs=900, orphan_secs=86400)
    assert str(claimed.id) in freed and str(manual.id) not in freed


# ── release / list my claims ──────────────────────────────────────────────────

def test_holder_releases_own_claim(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/release", json={"issue_number": issue.number, "reason": "out of scope"})
    assert r.status_code == 200, r.text
    assert r.json() == {"issue_number": issue.number, "released": True, "status": "open"}


def test_non_holder_cannot_release(client, db, repo, make_issue, agent_user, make_user):
    issue = make_issue()
    _claim(db, issue, make_user())
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/release", json={"issue_number": issue.number})
    assert r.status_code == 403


def test_list_my_claims(client, db, repo, make_issue, agent_user):
    mine, theirs = make_issue(), make_issue()
    _claim(db, mine, agent_user)
    client.set_user(agent_user)
    claims = client.get(f"{_base(repo)}/agent/claims").json()["claims"]
    assert [c["issue_number"] for c in claims] == [mine.number]
    assert claims[0]["lock_age_minutes"] is not None


# ── ready queue ───────────────────────────────────────────────────────────────

def test_queue_hides_others_claims_and_flags_mine(client, db, repo, make_issue, agent_user, make_user):
    free, mine, theirs = make_issue(), make_issue(), make_issue()
    _claim(db, mine, agent_user)
    _claim(db, theirs, make_user())
    client.set_user(agent_user)
    tasks = client.get(f"{_base(repo)}/tasks/queue").json()["tasks"]
    nums = {t["issue_number"]: t for t in tasks}
    assert free.number in nums and mine.number in nums and theirs.number not in nums
    assert nums[mine.number]["claimed_by_you"] is True
    all_tasks = client.get(f"{_base(repo)}/tasks/queue", params={"include_claimed": "true"}).json()["tasks"]
    assert theirs.number in {t["issue_number"] for t in all_tasks}


def test_queue_hides_unready_spec(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    gated = make_issue()
    link_issue_doc(gated, make_spec_doc())          # draft spec → not claimable
    ready_spec = make_issue()
    link_issue_doc(ready_spec, make_spec_doc(readiness="agent_ready", is_locked=True))
    tasks = {t["issue_number"] for t in client.get(f"{_base(repo)}/tasks/queue").json()["tasks"]}
    assert gated.number not in tasks and ready_spec.number in tasks
    tasks = {t["issue_number"] for t in
             client.get(f"{_base(repo)}/tasks/queue", params={"include_unready": "true"}).json()["tasks"]}
    assert gated.number in tasks
