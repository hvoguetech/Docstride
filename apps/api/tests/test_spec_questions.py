"""Spec clarifying/open questions — capture, answer, and refine (atlas #263).

Offline: the service logic (parse/dedup/answered-pairs) is exercised directly; the endpoints go
through the test client, and the refine run's Celery dispatch is spied (not executed).
"""

from app.services import spec_questions as sq


def _docs(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


# ── service: parse / capture / answered_pairs ──────────────────────────────────

def _texts(md):
    return [q["question"] for q in sq.parse_open_questions(md)]


def test_parse_open_questions_extracts_bullets():
    md = ("# Slack alerts\n\nSummary.\n\n## Open Questions\n"
          "- Which alert severities notify?\n* What retry policy?\n\n## Rollout\n- unrelated\n")
    assert _texts(md) == ["Which alert severities notify?", "What retry policy?"]


def test_parse_open_questions_absent_or_empty():
    assert sq.parse_open_questions("# Spec\n\nNo questions here.") == []
    assert sq.parse_open_questions("") == []


def test_parse_open_questions_bare_heading_and_label_lines():
    # The format a model actually produced: a bare (non-#) "Open questions" line + "Topic: q?"
    # lines with no bullets. The old parser missed all of these.
    md = (
        "# OMS\n\nSummary.\n\nOpen questions\n"
        "Platform: Is this a web app, desktop, or API? Single-user or multi-tenant?\n"
        "Payments: Handle processing, or reference an external system?\n"
    )
    assert _texts(md) == [
        "Platform: Is this a web app, desktop, or API? Single-user or multi-tenant?",
        "Payments: Handle processing, or reference an external system?",
    ]


def test_parse_open_questions_bold_heading_and_numbered():
    md = "## Spec\n\n**Open Questions:**\n1. Which auth provider?\n2) What SLA?\n"
    assert _texts(md) == ["Which auth provider?", "What SLA?"]


def test_parse_open_questions_extracts_mcq_options_and_multi():
    md = (
        "# App\n\n## Open Questions\n"
        "- Platform: web, desktop, or API? [web | desktop | API]\n"
        "- Which notifications (select all that apply)? [email | SMS | in-app]\n"
        "- What is the target launch date?\n"  # genuinely open-ended → no options
    )
    parsed = sq.parse_open_questions(md)
    assert parsed[0] == {"question": "Platform: web, desktop, or API?",
                         "options": ["web", "desktop", "API"], "multi": False}
    assert parsed[1]["options"] == ["email", "SMS", "in-app"] and parsed[1]["multi"] is True
    assert parsed[2]["options"] == [] and parsed[2]["multi"] is False


def test_capture_stores_options_and_multi(db, repo, owner, make_spec_doc):
    from app.models.document import SpecQuestion
    doc = make_spec_doc()
    n = sq.capture(db, doc, [
        {"question": "Platform?", "options": ["web", "API"], "multi": False},
        "Legacy free-text question?",  # plain string still supported
    ], "spec_planner")
    assert n == 2
    mcq = db.query(SpecQuestion).filter(SpecQuestion.question == "Platform?").first()
    assert mcq.options == ["web", "API"] and mcq.multi is False
    plain = db.query(SpecQuestion).filter(SpecQuestion.question == "Legacy free-text question?").first()
    assert plain.options == [] and plain.multi is False


def test_strip_open_questions_removes_section():
    md = "# OMS\n\nBody.\n\nOpen questions\nPlatform: web or API?\nPayments: external?\n"
    cleaned = sq.strip_open_questions(md)
    assert "Open questions" not in cleaned
    assert "Platform: web or API?" not in cleaned
    assert "Body." in cleaned
    # No section → returned unchanged.
    assert sq.strip_open_questions("# Spec\n\nBody only.") == "# Spec\n\nBody only."


def test_capture_dedups_by_normalized_text(db, repo, owner, make_spec_doc):
    from app.models.document import SpecQuestion
    doc = make_spec_doc()
    assert sq.capture(db, doc, ["Q one", "Q two"], "spec_planner") == 2
    # "Q one" / "  q ONE " normalize equal → only "Q three" is new.
    assert sq.capture(db, doc, ["Q one", "  q ONE ", "Q three"], "spec_planner") == 1
    rows = db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id).all()
    assert len(rows) == 3
    assert sq.capture(db, doc, [], "spec_writer") == 0  # empty is a no-op


# ── endpoints: list / answer / refine ──────────────────────────────────────────

def test_list_and_answer_flow(client, db, owner, repo, make_spec_doc):
    from app.models.document import SpecQuestion
    doc = make_spec_doc()
    sq.capture(db, doc, ["Which channels?"], "spec_planner")
    db.commit()
    qid = str(db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id).first().id)

    r = client.get(f"{_docs(owner, repo, doc)}/questions")
    assert r.status_code == 200, r.text
    assert r.json()["questions"][0]["status"] == "open"

    r = client.post(f"{_docs(owner, repo, doc)}/questions/{qid}/answer", json={"answer": "#ops"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "answered" and r.json()["answer"] == "#ops"

    assert sq.answered_pairs(db, doc.id) == [{"question": "Which channels?", "answer": "#ops"}]

    # An empty answer reopens the question.
    r = client.post(f"{_docs(owner, repo, doc)}/questions/{qid}/answer", json={"answer": "  "})
    assert r.json()["status"] == "open"
    assert sq.answered_pairs(db, doc.id) == []


def test_refine_requires_an_answered_question(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(f"{_docs(owner, repo, doc)}/refine")
    assert r.status_code == 400


def test_refine_gated_until_all_resolved_dismiss_unblocks(client, db, owner, repo, make_spec_doc, monkeypatch):
    """Refine is blocked while ANY question is open; dismissing the N/A one (with ≥1 answered)
    unblocks it, and un-dismissing re-blocks it."""
    from app.models.document import SpecQuestion
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay", lambda *a, **k: calls.append(a))

    doc = make_spec_doc()
    sq.capture(db, doc, ["Q1?", "Q2?"], "spec_writer")
    db.commit()
    qs = (db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id)
          .order_by(SpecQuestion.created_at).all())
    q1, q2 = str(qs[0].id), str(qs[1].id)

    client.post(f"{_docs(owner, repo, doc)}/questions/{q1}/answer", json={"answer": "A1"})
    # q2 still open → refine blocked, nothing dispatched.
    r = client.post(f"{_docs(owner, repo, doc)}/refine")
    assert r.status_code == 400 and "open" in r.json()["detail"].lower()
    assert not calls

    # Dismiss q2 → all resolved (one answered) → refine dispatches.
    d = client.post(f"{_docs(owner, repo, doc)}/questions/{q2}/dismiss")
    assert d.status_code == 200 and d.json()["status"] == "dismissed"
    r2 = client.post(f"{_docs(owner, repo, doc)}/refine")
    assert r2.status_code == 200, r2.text
    assert len(calls) == 1

    # Un-dismiss q2 → open again → refine re-blocked.
    d2 = client.post(f"{_docs(owner, repo, doc)}/questions/{q2}/dismiss")
    assert d2.json()["status"] == "open"
    assert client.post(f"{_docs(owner, repo, doc)}/refine").status_code == 400


def test_context_surfaces_answered_clarifications(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    """get_issue_context surfaces ANSWERED clarifications (authoritative facts) for the linked
    spec — and excludes still-open ones — so a fresh agent run consumes the decisions."""
    from app.models.document import SpecQuestion
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    sq.capture(db, doc, ["Which auth provider?", "What SLA?"], "spec_writer")
    q = db.query(SpecQuestion).filter(SpecQuestion.question == "Which auth provider?").first()
    q.answer = "Auth0"; q.status = "answered"
    db.flush()

    body = client.get(
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/context?issue_number={issue.number}"
    ).json()
    rc = body.get("resolved_clarifications")
    assert isinstance(rc, list) and len(rc) == 1                 # only the answered one
    assert rc[0]["question"] == "Which auth provider?" and rc[0]["answer"] == "Auth0"
    assert all(x["question"] != "What SLA?" for x in rc)          # open questions are NOT surfaced
    assert "resolved_clarifications" in body["agent_instructions"]  # framed as authoritative facts


def test_refine_launches_spec_writer_run(client, db, owner, repo, make_spec_doc, monkeypatch):
    from app.models.document import SpecQuestion
    from app.models.agent_trace import AgentRun
    from app.tasks import agent_tasks

    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay", lambda *a, **k: calls.append(a))

    doc = make_spec_doc()
    sq.capture(db, doc, ["Which channels?"], "spec_writer")
    db.commit()
    qid = str(db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id).first().id)
    client.post(f"{_docs(owner, repo, doc)}/questions/{qid}/answer", json={"answer": "#ops"})

    r = client.post(f"{_docs(owner, repo, doc)}/refine")
    assert r.status_code == 200, r.text
    run = db.query(AgentRun).filter(AgentRun.id == r.json()["run_id"]).first()
    assert run is not None and run.runtime == "spec_writer"
    assert run.engine_input["mode"] == "refine" and "#ops" in run.engine_input["prompt"]
    assert len(calls) == 1 and calls[0] == (r.json()["run_id"],)
