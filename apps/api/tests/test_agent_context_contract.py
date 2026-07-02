"""GET /agent/context response-shape contract (7i5.3).

The web agent page (AgentContext) expects task.issue_number, a FLAT spec_sections[] with
{id,title,status,agent_assignment,issue_number,pr_url,feedback,...}, and constraints[] as
GateRule OBJECTS. The backend previously emitted task.number / specs[] (docs) / string
constraints, so the page rendered blank. These tests pin the aligned shape (the page renders
with no frontend change; the agent still gets ACs/content as a superset).

Real-Postgres savepoint harness (conftest.py).
"""

from app.models.document import ACStatus
from app.models.gate import TransitionGate


def _ctx_url(repo, issue):
    return (
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/context"
        f"?issue_number={issue.number}"
    )


def test_context_task_and_spec_sections_shape(
    client, db, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    sec = make_section(doc)
    section_issue = make_issue()
    sec.linked_issue_id = section_issue.id  # so the section resolves a linked issue_number
    make_ac(sec, status=ACStatus.met, evidence="https://ci/1")
    db.flush()

    resp = client.get(_ctx_url(repo, issue))
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # task carries issue_number (the UI contract), not only number.
    assert body["task"]["issue_number"] == issue.number

    # spec_sections is the flat UI shape; 'specs' (old docs shape) is gone.
    assert "specs" not in body
    assert isinstance(body["spec_sections"], list) and body["spec_sections"]
    s = next(x for x in body["spec_sections"] if x["id"] == str(sec.id))
    for key in ("id", "title", "status", "agent_assignment", "issue_number", "pr_url", "feedback"):
        assert key in s, f"spec_section missing UI field: {key}"
    assert s["issue_number"] == section_issue.number
    # ACs are kept as a superset for the agent.
    assert s["acceptance_criteria"][0]["status"] == "met"


def test_context_constraints_are_objects(client, db, repo, make_issue):
    db.add(TransitionGate(
        repository_id=repo.id,
        name="AC gate",
        from_state="open",
        to_state="closed",
        enabled=True,
        conditions=[{"type": "all_acceptance_criteria_met"}],
    ))
    issue = make_issue()
    db.flush()

    body = client.get(_ctx_url(repo, issue)).json()
    assert body["constraints"], "expected at least one constraint"
    c = body["constraints"][0]
    assert isinstance(c, dict)
    assert c["type"] == "all_acceptance_criteria_met"
    assert c["name"] == "AC gate"
    assert "description" in c


def test_context_exposes_qualified_commit_reference(client, db, repo, make_issue):
    """Phase 4: the agent context carries a qualified commit reference + a commit
    instruction so agent work self-links back to the issue."""
    issue = make_issue()
    db.flush()
    body = client.get(_ctx_url(repo, issue)).json()
    expected = f"{repo.owner.username}/{repo.name}#{issue.number}"
    assert body["commit_reference"] == expected
    assert expected in body["agent_instructions"]["commit"]


def test_context_exposes_tech_stack(client, db, repo, support_ws, make_issue):
    """The agent context carries the workspace's resolved tech stack (palette + app stacks)
    so the Architect builds within it."""
    from app.services import tech_stack as ts
    repo.workspace_id = support_ws.id
    db.flush()
    ts.upsert_workspace_profile(db, support_ws.id, ts.with_derived_capabilities({
        "providers": {"railway": {"services": ["Postgres", "Redis"]}},
        "stacks": {"backend": ["Node.js"], "frontend": ["Next.js"]},
    }))
    issue = make_issue()
    db.flush()
    body = client.get(_ctx_url(repo, issue)).json()
    ts_ctx = body["tech_stack"]
    assert "railway:Postgres" in ts_ctx["palette"]
    assert ts_ctx["stacks"]["backend"] == ["Node.js"]
    assert "relational_db" in ts_ctx["capabilities"]
    assert "tech_stack" in body["agent_instructions"]
