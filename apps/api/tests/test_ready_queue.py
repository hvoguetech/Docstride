"""P1 (Postgres consolidation): the dependency graph + agent ready-queue.

Replaces the Dolt ``ready_issues`` view with real cross-issue blocking sourced from
the ``issue_dependencies`` table (services/issue_graph). Covers:
  - a blocked issue is hidden from the queue until its blocker closes,
  - queue ordering (priority critical->low, then created_at),
  - claimed/locked work is NOT excluded (plan §9.2 decision),
  - the POST /{bead_id}/dependency endpoint writes a real edge,
  - self-dependencies are rejected,
  - decompose creates Issue rows + a sequential blocking chain.

Uses the real-Postgres savepoint harness in conftest.py.
"""

import datetime as dt
import uuid

import pytest

from app.models.issue import IssueState, IssuePriority
from app.models.issue_dependency import IssueDependency
from app.services import issue_graph


def _queue_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/queue"


def _dep_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}/dependency"


def _decompose_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}/decompose"


def _queue_numbers(client, repo):
    resp = client.get(_queue_url(repo))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "postgres"
    return [t["issue_number"] for t in body["tasks"]]


def test_blocked_issue_hidden_until_blocker_closed(client, db, repo, make_issue):
    blocker = make_issue()                 # B
    blocked = make_issue()                 # A depends on B
    issue_graph.add_dependency(db, blocked.id, blocker.id)
    db.flush()

    nums = _queue_numbers(client, repo)
    assert blocker.number in nums
    assert blocked.number not in nums      # hidden while the blocker is open

    # Closing the blocker unblocks A.
    blocker.state = IssueState.CLOSED
    db.flush()
    nums2 = _queue_numbers(client, repo)
    assert blocked.number in nums2


def test_queue_ordered_by_priority_then_created_at(client, db, repo, make_issue):
    low = make_issue()
    crit = make_issue()
    normal = make_issue()
    high = make_issue()
    low.priority = IssuePriority.LOW
    crit.priority = IssuePriority.CRITICAL
    normal.priority = IssuePriority.NORMAL
    high.priority = IssuePriority.HIGH
    db.flush()

    nums = _queue_numbers(client, repo)
    assert nums == [crit.number, high.number, normal.number, low.number]


def test_queue_includes_locked_work(client, db, repo, make_issue):
    """Claim contention is resolved at claim time (HTTP 423), so locked work stays
    visible in the queue — the deliberate §9.2 behaviour."""
    iss = make_issue()
    iss.is_locked = True
    db.flush()
    assert iss.number in _queue_numbers(client, repo)


def test_dependency_endpoint_writes_edge_and_blocks_queue(client, db, repo, make_issue):
    a = make_issue(external_ref="bd-A")
    b = make_issue(external_ref="bd-B")
    db.flush()

    resp = client.post(_dep_url(repo, "bd-A"), json={"depends_on": "bd-B"})
    assert resp.status_code == 200, resp.text

    edge = (
        db.query(IssueDependency)
        .filter_by(issue_id=a.id, depends_on_issue_id=b.id, type="blocks")
        .one()
    )
    assert edge.created_by is not None

    nums = _queue_numbers(client, repo)
    assert b.number in nums
    assert a.number not in nums


def test_dependency_endpoint_resolves_by_uuid(client, db, repo, make_issue):
    a = make_issue()
    b = make_issue()
    db.flush()
    resp = client.post(_dep_url(repo, str(a.id)), json={"depends_on": str(b.id)})
    assert resp.status_code == 200, resp.text
    assert (
        db.query(IssueDependency).filter_by(issue_id=a.id, depends_on_issue_id=b.id).count()
        == 1
    )


def test_self_dependency_rejected(client, db, repo, make_issue):
    make_issue(external_ref="bd-self")
    db.flush()
    resp = client.post(_dep_url(repo, "bd-self"), json={"depends_on": "bd-self"})
    assert resp.status_code == 400


def test_missing_dependency_target_404(client, db, repo, make_issue):
    make_issue(external_ref="bd-real")
    db.flush()
    resp = client.post(_dep_url(repo, "bd-real"), json={"depends_on": "bd-ghost"})
    assert resp.status_code == 404


def test_decompose_creates_issues_and_sequential_edges(client, db, repo, make_issue):
    parent = make_issue(external_ref="bd-P")
    db.flush()

    resp = client.post(
        _decompose_url(repo, "bd-P"),
        json={
            "subtasks": [
                {"title": "one", "description": "d1", "priority": 1},
                {"title": "two", "description": "d2"},
                {"title": "three"},
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["subtasks_created"] == 3
    assert data["parent_issue_id"] == str(parent.id)

    child_ids = [uuid.UUID(s["issue_id"]) for s in data["subtasks"]]
    # P3: decomposed children default to type='task'.
    from app.models.issue import Issue as _Issue
    assert db.get(_Issue, child_ids[0]).type == "task"
    # 'blocks' chain wired EXACTLY child[1]<-child[0], child[2]<-child[1] (not a star).
    blocks_edges = set(
        db.query(IssueDependency.issue_id, IssueDependency.depends_on_issue_id)
        .filter(
            IssueDependency.issue_id.in_(child_ids),
            IssueDependency.type == "blocks",
        )
        .all()
    )
    assert blocks_edges == {
        (child_ids[1], child_ids[0]),
        (child_ids[2], child_ids[1]),
    }
    # Each child carries a 'parent' edge to the parent (inert for the queue).
    parent_links = set(
        e[0]
        for e in db.query(IssueDependency.issue_id)
        .filter(
            IssueDependency.issue_id.in_(child_ids),
            IssueDependency.type == "parent",
            IssueDependency.depends_on_issue_id == parent.id,
        )
        .all()
    )
    assert parent_links == set(child_ids)

    # Only the first child is ready; the rest are blocked by their predecessor.
    nums = _queue_numbers(client, repo)
    assert data["subtasks"][0]["issue_number"] in nums
    assert data["subtasks"][1]["issue_number"] not in nums
    assert data["subtasks"][2]["issue_number"] not in nums
    # The parent has no blockers, so it stays ready.
    assert parent.number in nums


# ── coverage the adversarial review flagged as missing ───────────────────────


def test_non_blocking_edge_does_not_hide_issue(client, db, repo, make_issue):
    """Only 'blocks' edges gate readiness — a 'related'/'parent' edge to an OPEN
    issue must NOT hide the dependent from the queue (issue_graph.py type filter)."""
    a = make_issue()
    b = make_issue()  # stays open
    issue_graph.add_dependency(db, a.id, b.id, type="related")
    db.flush()
    nums = _queue_numbers(client, repo)
    assert a.number in nums
    assert b.number in nums


def test_queue_orders_by_created_at_within_priority(client, db, repo, make_issue):
    """Equal priority -> ordered by created_at ascending. Set created_at out of
    insertion order to prove the sort key is created_at, not insert order."""
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    a = make_issue()
    b = make_issue()
    c = make_issue()
    a.created_at = base + dt.timedelta(hours=2)
    b.created_at = base + dt.timedelta(hours=1)
    c.created_at = base + dt.timedelta(hours=3)
    db.flush()
    nums = _queue_numbers(client, repo)
    assert nums == [b.number, a.number, c.number]


def test_queue_number_tiebreak_when_created_at_equal(client, db, repo, make_issue):
    """Equal priority AND equal created_at -> deterministic order by Issue.number."""
    ts = dt.datetime(2026, 2, 2, 12, 0, tzinfo=dt.timezone.utc)
    a = make_issue()  # lower number (make_issue increments)
    b = make_issue()
    a.created_at = ts
    b.created_at = ts
    db.flush()
    nums = _queue_numbers(client, repo)
    assert nums.index(a.number) < nums.index(b.number)


def test_duplicate_dependency_is_idempotent(client, db, repo, make_issue):
    a = make_issue(external_ref="dup-A")
    b = make_issue(external_ref="dup-B")
    db.flush()
    r1 = client.post(_dep_url(repo, "dup-A"), json={"depends_on": "dup-B"})
    r2 = client.post(_dep_url(repo, "dup-A"), json={"depends_on": "dup-B"})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text  # a non-idempotent insert would 500 here
    assert (
        db.query(IssueDependency).filter_by(issue_id=a.id, depends_on_issue_id=b.id).count()
        == 1
    )


def test_two_cycle_rejected_via_endpoint(client, db, repo, make_issue):
    a = make_issue(external_ref="cy-A")
    b = make_issue(external_ref="cy-B")
    db.flush()
    r1 = client.post(_dep_url(repo, "cy-A"), json={"depends_on": "cy-B"})  # B blocks A
    assert r1.status_code == 200, r1.text
    r2 = client.post(_dep_url(repo, "cy-B"), json={"depends_on": "cy-A"})  # would cycle
    assert r2.status_code == 400
    nums = _queue_numbers(client, repo)
    assert b.number in nums
    assert a.number not in nums


def test_longer_cycle_rejected_at_service(db, repo, make_issue):
    a = make_issue()
    b = make_issue()
    c = make_issue()
    db.flush()
    issue_graph.add_dependency(db, a.id, b.id)  # A depends on B
    issue_graph.add_dependency(db, b.id, c.id)  # B depends on C
    with pytest.raises(ValueError):
        issue_graph.add_dependency(db, c.id, a.id)  # C->A closes the cycle


def test_add_dependency_rejects_self_edge_at_service(db, repo, make_issue):
    x = make_issue()
    db.flush()
    with pytest.raises(ValueError):
        issue_graph.add_dependency(db, x.id, x.id)


def test_decompose_empty_subtasks(client, db, repo, make_issue):
    make_issue(external_ref="bd-empty")
    db.flush()
    before = db.query(IssueDependency).count()
    resp = client.post(_decompose_url(repo, "bd-empty"), json={"subtasks": []})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["subtasks_created"] == 0
    assert data["subtasks"] == []
    assert data["errors"] == []
    assert db.query(IssueDependency).count() == before


def test_foreign_repo_issue_never_in_queue(client, db, repo, make_issue, make_user):
    """The queue is repo-scoped: an open issue in another repo must not appear."""
    from app.models.repository import Repository, RepositoryVisibility
    from app.models.issue import Issue

    mine = make_issue()
    owner2 = make_user()
    repo2 = Repository(
        owner_id=owner2.id,
        name=f"other_{uuid.uuid4().hex[:8]}",
        visibility=RepositoryVisibility.PRIVATE,
    )
    db.add(repo2)
    db.flush()
    foreign = Issue(
        repository_id=repo2.id,
        number=999000,
        title="foreign",
        author_id=owner2.id,
        state=IssueState.OPEN,
    )
    db.add(foreign)
    db.flush()

    nums = _queue_numbers(client, repo)
    assert mine.number in nums
    assert foreign.number not in nums


# ── queue filters (atlas #122): priority / type / release ────────────────────

def test_queue_filters_by_priority(client, db, repo, make_issue):
    crit = make_issue(); crit.priority = IssuePriority.CRITICAL
    low = make_issue(); low.priority = IssuePriority.LOW
    db.flush()
    nums = [t["issue_number"] for t in client.get(_queue_url(repo) + "?priority=critical").json()["tasks"]]
    assert crit.number in nums and low.number not in nums


def test_queue_filters_by_type(client, db, repo, make_issue):
    bug = make_issue(); bug.type = "bug"
    task = make_issue()  # default type == "task"
    db.flush()
    body = client.get(_queue_url(repo) + "?type=bug").json()
    nums = [t["issue_number"] for t in body["tasks"]]
    assert bug.number in nums and task.number not in nums
    assert next(t for t in body["tasks"] if t["issue_number"] == bug.number)["type"] == "bug"


def test_queue_unknown_release_name_is_empty(client, db, repo, make_issue):
    make_issue()
    body = client.get(_queue_url(repo) + "?release=no-such-release").json()
    assert body["tasks"] == []


# ── dependency by issue NUMBER (atlas #127: resolve_issue number fallback) ───

def test_resolve_issue_by_number(db, repo, make_issue):
    iss = make_issue()
    db.flush()
    got = issue_graph.resolve_issue(db, repo.id, str(iss.number))
    assert got is not None and got.id == iss.id


def test_dependency_by_issue_number(client, db, repo, make_issue):
    a = make_issue()
    b = make_issue()
    db.flush()
    # a is blocked by b, addressed by plain issue numbers (what agents use)
    resp = client.post(_dep_url(repo, str(a.number)), json={"depends_on": str(b.number)})
    assert resp.status_code == 200, resp.text
    nums = _queue_numbers(client, repo)
    assert b.number in nums and a.number not in nums  # a hidden until b closes
