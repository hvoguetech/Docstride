"""GET /runs repo scoping — the Runs tab must show only THIS project's runs.

Regression for the cross-project bleed: unlinked-but-repo-attributed runs were surfaced on
every project's Runs page via an issue_id-only orphan clause. Scoping now keys on the
denormalized AgentRun.repository_id (+ bound issue), and globally-unattributed orphans appear
only in the unfiltered list. Runs against dev Postgres; client authenticates as the repo owner.
"""
from app.models.agent_trace import AgentRun
from app.models.repository import Repository, RepositoryVisibility


def _run(db, *, repo_id=None, issue_id=None, owner_id=None, name="r"):
    r = AgentRun(repository_id=repo_id, issue_id=issue_id, agent_user_id=owner_id,
                 agent_name=name, status="completed")
    db.add(r)
    db.flush()
    return r


def test_runs_are_scoped_to_the_requested_repo(client, db, owner, repo, make_issue):
    # A second repo owned by the same user (so both are "accessible").
    repo2 = Repository(owner_id=owner.id, name="other-repo", visibility=RepositoryVisibility.PRIVATE)
    db.add(repo2)
    db.flush()

    here = _run(db, repo_id=repo.id, owner_id=owner.id, name="here")            # attributed to this repo, unlinked
    here_issue = make_issue()
    here_linked = _run(db, issue_id=here_issue.id, owner_id=owner.id, name="linked")  # bound to an issue in this repo
    other = _run(db, repo_id=repo2.id, owner_id=owner.id, name="other")         # attributed to a DIFFERENT repo
    orphan = _run(db, owner_id=owner.id, name="orphan")                          # no repo, no issue (global orphan)
    db.flush()

    resp = client.get(f"/api/v1/runs?owner={owner.username}&repo={repo.name}&limit=200")
    assert resp.status_code == 200
    ids = {r["run_id"] for r in resp.json()["runs"]}

    assert str(here.id) in ids           # this repo's unlinked run shows
    assert str(here_linked.id) in ids    # this repo's issue-bound run shows
    assert str(other.id) not in ids      # the other project's run must NOT leak in
    assert str(orphan.id) not in ids     # global orphans don't belong to a specific project


def test_runs_scoped_to_epic_subtree(client, db, owner, repo, make_issue):
    """epic_number scopes to the epic + its stories' runs (spec-wise) — via primary issue OR a
    RunBead link — and excludes runs on unrelated issues."""
    from app.models.agent_trace import RunBead
    from app.services import issue_graph

    epic = make_issue()
    story = make_issue()
    other = make_issue()                       # unrelated issue in the same repo
    issue_graph.set_parent(db, story.id, epic.id, created_by=owner.id)
    db.flush()

    r_epic = _run(db, issue_id=epic.id, owner_id=owner.id, name="planner")      # linked to the epic
    r_story = _run(db, issue_id=story.id, owner_id=owner.id, name="coding")     # linked to a story (code build)
    r_other = _run(db, issue_id=other.id, owner_id=owner.id, name="unrelated")  # a different issue
    r_bead = _run(db, repo_id=repo.id, owner_id=owner.id, name="beadlinked")    # linked to the story via RunBead
    db.add(RunBead(run_id=r_bead.id, issue_id=story.id))
    db.flush()

    resp = client.get(
        f"/api/v1/runs?owner={owner.username}&repo={repo.name}&epic_number={epic.number}&limit=200")
    assert resp.status_code == 200
    ids = {r["run_id"] for r in resp.json()["runs"]}

    assert str(r_epic.id) in ids       # epic-linked run
    assert str(r_story.id) in ids      # story-linked run (the code build)
    assert str(r_bead.id) in ids       # RunBead-linked run
    assert str(r_other.id) not in ids  # unrelated issue's run is excluded


def test_runs_scoped_by_document_union_epic(client, db, owner, repo, make_issue):
    """document_id = doc-tagged runs (pre-epic drafting) UNION the doc's epic-subtree runs (builds).
    Covers the authoring window before /plan/create creates the epic."""
    from app.models.document import Document
    from app.models.reference import issue_document_table
    from app.services import issue_graph

    doc = Document(repository_id=repo.id, title="Spec", author_id=owner.id, readiness="draft")
    db.add(doc)
    db.flush()

    epic = make_issue()
    story = make_issue()
    other = make_issue()
    issue_graph.set_parent(db, story.id, epic.id, created_by=owner.id)
    db.execute(issue_document_table.insert().values(issue_id=epic.id, document_id=doc.id))
    db.flush()

    r_draft = _run(db, repo_id=repo.id, owner_id=owner.id, name="spec-writer")   # doc-tagged, pre-epic
    r_draft.engine_input = {"document_id": str(doc.id)}
    r_story = _run(db, issue_id=story.id, owner_id=owner.id, name="coding")       # epic subtree (build)
    r_other = _run(db, issue_id=other.id, owner_id=owner.id, name="unrelated")
    db.flush()

    resp = client.get(
        f"/api/v1/runs?owner={owner.username}&repo={repo.name}&document_id={doc.id}&limit=200")
    assert resp.status_code == 200
    ids = {r["run_id"] for r in resp.json()["runs"]}
    assert str(r_draft.id) in ids      # doc-tagged drafting run (before any epic)
    assert str(r_story.id) in ids      # epic-subtree build run
    assert str(r_other.id) not in ids  # unrelated issue's run excluded


def test_unfiltered_list_includes_own_orphans(client, db, owner, repo):
    orphan = _run(db, owner_id=owner.id, name="orphan")   # no repo, no issue, mine
    db.flush()
    resp = client.get("/api/v1/runs?limit=200")            # no owner/repo → global list
    assert resp.status_code == 200
    ids = {r["run_id"] for r in resp.json()["runs"]}
    assert str(orphan.id) in ids


def test_by_id_run_reads_block_non_members(client, db, owner, repo, make_user):
    """A run in someone else's repo must not be readable by a stranger via a guessed id —
    detail, events, churn, and outcome all 404 (never leaked)."""
    run = _run(db, repo_id=repo.id, owner_id=owner.id, name="theirs")
    db.flush()

    client.set_user(owner)  # the owner can read it
    assert client.get(f"/api/v1/runs/{run.id}").status_code == 200

    stranger = make_user()  # not a member of the repo's workspace
    client.set_user(stranger)
    assert client.get(f"/api/v1/runs/{run.id}").status_code == 404
    assert client.get(f"/api/v1/runs/{run.id}/events").status_code == 404
    assert client.get(f"/api/v1/runs/{run.id}/churn").status_code == 404
    assert client.get(f"/api/v1/runs/{run.id}/outcome").status_code == 404


def test_own_unattributed_run_is_owner_only(client, db, owner, make_user):
    """An unattributed run (no repo, no issue) is readable only by the user who ran it."""
    stranger = make_user()
    run = _run(db, owner_id=stranger.id, name="orphan")
    db.flush()

    client.set_user(stranger)
    assert client.get(f"/api/v1/runs/{run.id}").status_code == 200   # own run
    client.set_user(owner)
    assert client.get(f"/api/v1/runs/{run.id}").status_code == 404   # not theirs, unattributed
