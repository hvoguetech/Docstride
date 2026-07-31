"""Reuse of captured user directions (atlas #178) — the second half of #174.

Capture tagged every human message kickoff|steer|interrupt on
``agent_trace_events.message_subtype``. ``direction_reuse.recurring_directions`` mines those
into a ranked, deduped, repo-scoped digest of the directions people keep giving agents, and
``GET /repos/{owner}/{repo}/context/directions`` exposes it. Covered here:

* grouping + ranking (distinct-runs, then occurrences, then recency),
* subtype filter (kickoff opt-in) and the interrupt-marker strip,
* min_occurrences (recurring-only) and the since_days window,
* repository scope isolation (no cross-repo leak),
* the read endpoint (happy path + 422 on a bad subtype).

Real-Postgres savepoint harness (conftest.py); needs schema at >= migration 0032.
"""

from datetime import datetime, timedelta, timezone

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.models.document import ContextType, ContextStatus
from app.services import direction_reuse, context_assembly

BASE = datetime(2026, 7, 1, 12, 0, 0, tzinfo=timezone.utc)


def _run(db, repository_id):
    run = AgentRun(repository_id=repository_id, agent_name="claude-code")
    db.add(run)
    db.flush()
    return run


def _seq_counter():
    n = {"v": -1}

    def _next():
        n["v"] += 1
        return n["v"]

    return _next


def _msg(db, run, subtype, text, *, minute, seq):
    ev = AgentTraceEvent(
        run_id=run.id,
        seq=seq,
        type="message",
        role="user",
        message_subtype=subtype,
        preview=text,
        created_at=BASE + timedelta(minutes=minute),
    )
    db.add(ev)
    db.flush()
    return ev


# ── grouping + ranking ───────────────────────────────────────────────────────


def test_ranks_by_distinct_runs_then_occurrences(db, repo):
    run_a, run_b, run_c = _run(db, repo.id), _run(db, repo.id), _run(db, repo.id)
    # "use postgres" across TWO runs (distinct_runs=2), case/whitespace-normalized.
    _msg(db, run_a, "steer", "Use Postgres", minute=1, seq=0)
    _msg(db, run_b, "steer", "use   postgres", minute=2, seq=0)
    # "add tests" twice in ONE run (distinct_runs=1, occurrences=2).
    _msg(db, run_a, "steer", "add tests", minute=3, seq=1)
    _msg(db, run_a, "steer", "add tests", minute=4, seq=2)
    # "rename to Y" once (distinct_runs=1, occurrences=1).
    _msg(db, run_c, "steer", "rename to Y", minute=5, seq=0)

    res = direction_reuse.recurring_directions(db, repo.id)
    texts = [d["text"] for d in res["directions"]]
    # Representative text is the LATEST occurrence (whitespace-collapsed): the minute=2
    # "use   postgres" is more recent than minute=1 "Use Postgres", so it wins.
    assert texts == ["use postgres", "add tests", "rename to Y"], texts

    pg = res["directions"][0]
    assert pg["distinct_runs"] == 2 and pg["occurrences"] == 2
    assert pg["subtypes"] == ["steer"]
    assert len(pg["example_run_ids"]) == 2
    assert res["directions"][1]["distinct_runs"] == 1
    assert res["directions"][1]["occurrences"] == 2
    assert res["total"] == 3


# ── near-duplicate clustering ─────────────────────────────────────────────────


def test_near_duplicate_phrasings_merge(db, repo):
    run_a, run_b, run_c = _run(db, repo.id), _run(db, repo.id), _run(db, repo.id)
    _msg(db, run_a, "steer", "run the tests", minute=1, seq=0)
    _msg(db, run_b, "steer", "run tests please", minute=2, seq=0)  # more recent → representative
    _msg(db, run_c, "steer", "use postgres", minute=3, seq=0)      # unrelated → must NOT merge

    res = direction_reuse.recurring_directions(db, repo.id)
    # "run the tests" + "run tests please" collapse to one direction across two runs.
    merged = next(d for d in res["directions"] if "run" in d["text"])
    assert merged["text"] == "run tests please"          # latest phrasing wins
    assert merged["occurrences"] == 2 and merged["distinct_runs"] == 2
    assert {d["text"] for d in res["directions"]} == {"run tests please", "use postgres"}

    # cluster=False keeps the raw exact-text groups apart.
    raw = direction_reuse.recurring_directions(db, repo.id, cluster=False)
    assert {d["text"] for d in raw["directions"]} == {
        "run the tests", "run tests please", "use postgres",
    }
    assert raw["clustered"] is False and res["clustered"] is True


def test_clustering_does_not_over_merge_single_token(db, repo):
    run = _run(db, repo.id)
    _msg(db, run, "steer", "test", minute=1, seq=0)
    _msg(db, run, "steer", "run tests", minute=2, seq=1)
    # A single-token direction must match exactly, so "test" and "run tests" stay separate.
    res = direction_reuse.recurring_directions(db, repo.id)
    assert {d["text"] for d in res["directions"]} == {"test", "run tests"}


# ── noise / approval filtering (grounded in production audit) ─────────────────


def test_approvals_and_acks_are_filtered_out(db, repo):
    run = _run(db, repo.id)
    # Real production top-of-list chatter that is NOT reusable guidance.
    for i, t in enumerate(["yes do that", "ok commit", "continue", "yes commit it", "yok push"]):
        _msg(db, run, "steer", t, minute=i, seq=i)
    # A genuine standing direction survives.
    _msg(db, run, "steer", "run the tests before handing off", minute=10, seq=10)

    res = direction_reuse.recurring_directions(db, repo.id)
    assert [d["text"] for d in res["directions"]] == ["run the tests before handing off"]
    assert res["filtered_noise"] == 5

    # filter_noise=False shows the raw capture (chatter included).
    raw = direction_reuse.recurring_directions(db, repo.id, filter_noise=False)
    assert len(raw["directions"]) == 6 and raw["filtered_noise"] == 0


def test_harness_system_messages_are_filtered(db, repo):
    run = _run(db, repo.id)
    _msg(db, run, "kickoff",
         "<task-notification> <task-id>bftpssupw</task-id> <tool-use-id>toolu_01</tool-use-id>",
         minute=1, seq=0)
    _msg(db, run, "steer", "add auth to the settings page", minute=2, seq=1)

    res = direction_reuse.recurring_directions(db, repo.id, subtypes=["kickoff", "steer"])
    assert [d["text"] for d in res["directions"]] == ["add auth to the settings page"]
    assert res["filtered_noise"] == 1


def test_image_marker_stripped_but_real_direction_kept(db, repo):
    run = _run(db, repo.id)
    _msg(db, run, "steer", "[Image #1] the Team tab layout wastes horizontal space", minute=1, seq=0)
    res = direction_reuse.recurring_directions(db, repo.id)
    assert [d["text"] for d in res["directions"]] == ["the Team tab layout wastes horizontal space"]


# ── subtype filter: kickoff is opt-in ─────────────────────────────────────────


def test_kickoff_excluded_by_default_but_opt_in(db, repo):
    run = _run(db, repo.id)
    _msg(db, run, "kickoff", "build the whole feature", minute=1, seq=0)
    _msg(db, run, "steer", "use uv not pip", minute=2, seq=1)

    default = direction_reuse.recurring_directions(db, repo.id)
    assert [d["text"] for d in default["directions"]] == ["use uv not pip"]

    with_kickoff = direction_reuse.recurring_directions(
        db, repo.id, subtypes=["kickoff", "steer"]
    )
    assert {d["text"] for d in with_kickoff["directions"]} == {
        "build the whole feature",
        "use uv not pip",
    }


def test_invalid_subtype_raises(db, repo):
    try:
        direction_reuse.recurring_directions(db, repo.id, subtypes=["bogus"])
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ValueError for an unknown subtype")


# ── interrupt marker handling ─────────────────────────────────────────────────


def test_bare_interrupt_marker_dropped_but_trailing_instruction_kept(db, repo):
    run = _run(db, repo.id)
    # Bare ESC marker → nothing reusable → dropped.
    _msg(db, run, "interrupt", "[Request interrupted by user]", minute=1, seq=0)
    # Marker carrying a real redirection → the redirection is kept, marker stripped.
    _msg(
        db, run, "interrupt",
        "[Request interrupted by user for tool use] actually revert that",
        minute=2, seq=1,
    )
    res = direction_reuse.recurring_directions(db, repo.id)
    assert [d["text"] for d in res["directions"]] == ["actually revert that"]
    assert res["directions"][0]["subtypes"] == ["interrupt"]


# ── min_occurrences: recurring-only ──────────────────────────────────────────


def test_min_occurrences_keeps_only_recurring(db, repo):
    run_a, run_b = _run(db, repo.id), _run(db, repo.id)
    _msg(db, run_a, "steer", "run the linter", minute=1, seq=0)
    _msg(db, run_b, "steer", "run the linter", minute=2, seq=0)
    _msg(db, run_a, "steer", "one-off thing", minute=3, seq=1)

    recurring = direction_reuse.recurring_directions(db, repo.id, min_occurrences=2)
    assert [d["text"] for d in recurring["directions"]] == ["run the linter"]
    # min_occurrences=1 (default) is the full digest.
    assert len(direction_reuse.recurring_directions(db, repo.id)["directions"]) == 2


# ── recency window ────────────────────────────────────────────────────────────


def test_since_days_window(db, repo):
    run = _run(db, repo.id)
    now = BASE + timedelta(minutes=10)
    _msg(db, run, "steer", "recent direction", minute=9, seq=0)          # 1 min ago
    _msg(db, run, "steer", "ancient direction", minute=-3000, seq=1)      # ~2 days ago

    res = direction_reuse.recurring_directions(db, repo.id, since_days=1, now=now)
    assert [d["text"] for d in res["directions"]] == ["recent direction"]


# ── scope isolation ───────────────────────────────────────────────────────────


def test_directions_are_repo_scoped(db, repo, make_user):
    other_owner = make_user(user_type="human")
    from app.models.repository import Repository, RepositoryVisibility

    other = Repository(owner_id=other_owner.id, name="other-repo", visibility=RepositoryVisibility.PRIVATE)
    db.add(other)
    db.flush()

    _msg(db, _run(db, repo.id), "steer", "mine only", minute=1, seq=0)
    _msg(db, _run(db, other.id), "steer", "other repo secret", minute=1, seq=0)

    res = direction_reuse.recurring_directions(db, repo.id)
    assert [d["text"] for d in res["directions"]] == ["mine only"]


# ── read endpoint ─────────────────────────────────────────────────────────────


def test_directions_endpoint(client, db, repo, owner):
    run = _run(db, repo.id)
    _msg(db, run, "steer", "use Postgres", minute=1, seq=0)
    _msg(db, run, "kickoff", "build it", minute=0, seq=1)

    url = f"/api/v1/repos/{owner.username}/{repo.name}/context/directions"
    resp = client.get(url)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [d["text"] for d in body["directions"]] == ["use Postgres"]  # kickoff excluded
    assert body["subtypes"] == ["steer", "interrupt"]

    # 422 on an unknown subtype.
    bad = client.get(url, params={"subtypes": "bogus"})
    assert bad.status_code == 422


# ── promotion → durable-knowledge context unit ────────────────────────────────


def test_promote_creates_retrievable_context_unit(db, repo, owner):
    doc, created = direction_reuse.promote_direction(
        db, repo, owner, text="always run the tests before handing off"
    )
    assert created is True
    assert doc.context_type == ContextType.durable_knowledge
    assert doc.context_status == ContextStatus.active
    assert doc.authored_by_type == "human"          # owner is a human principal
    assert doc.verified_by_human is False            # human ratifies later via verify
    assert doc.current_revision_id is not None

    # The whole point: it now flows through the ranked context window for a matching task.
    window = context_assembly.assemble(
        db, repository_id=repo.id, workspace_id=repo.workspace_id, query="run the tests"
    )
    assert str(doc.id) in {it.get("source_document_id") for it in window["items"]}


def test_promote_is_idempotent_by_title(db, repo, owner):
    first, created1 = direction_reuse.promote_direction(db, repo, owner, text="use uv not pip")
    second, created2 = direction_reuse.promote_direction(db, repo, owner, text="use uv not pip")
    assert created1 is True and created2 is False
    assert first.id == second.id                     # re-promote revised, not duplicated


def test_promote_endpoint(client, db, repo, owner):
    url = f"/api/v1/repos/{owner.username}/{repo.name}/context/directions/promote"
    resp = client.post(url, json={"text": "prefer composition over inheritance"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] is True
    assert body["context_type"] == "durable_knowledge"
    assert body["title"].startswith("Direction:")

    # Same text again → idempotent (no duplicate unit).
    again = client.post(url, json={"text": "prefer composition over inheritance"})
    assert again.status_code == 200
    assert again.json()["created"] is False
