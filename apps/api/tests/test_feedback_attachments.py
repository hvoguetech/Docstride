"""Files on a feedback note (docs/agent-loop-plan.md, step 5 follow-up).

A person can attach up to 5 files to a note — uploaded first through the repo's attachments endpoint, then
linked when the note is added. The Feedback card lists them; an agent's get_feedback gets .md / .txt files as
text (capped) and every other file as a link; the person who wrote the note can take a file off it while the
note is still open.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.attachment import Attachment
from app.models.feedback import FeedbackItem
from app.services import feedback

PNG = b"\x89PNG\r\n\x1a\n\x00\x00fake-image-bytes"
MD = "# Brief\n\nThe avatar sits 8px too low on the profile page.\n"


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _upload(client, repo, name="brief.md", content=None, ct="text/markdown"):
    data = MD.encode() if content is None else content
    r = client.post(f"{_repo(repo)}/attachments", files={"file": (name, data, ct)})
    assert r.status_code == 200, r.text
    return r.json()


def _add(client, repo, issue, ids=None, body="Spacing around the avatar is off", severity="should"):
    return client.post(f"{_iss(repo, issue)}/feedback-items",
                       json={"body": body, "severity": severity, "attachment_ids": ids or []})


def test_a_note_carries_the_files_attached_to_it(client, repo, make_issue):
    issue = make_issue()
    md, png = _upload(client, repo), _upload(client, repo, "shot.png", PNG, "image/png")
    r = _add(client, repo, issue, [md["id"], png["id"]])
    assert r.status_code == 201, r.text
    files = r.json()["item"]["attachments"]
    assert [f["filename"] for f in files] == ["brief.md", "shot.png"]
    assert files[0]["size"] == len(MD.encode()) and files[0]["content_type"] == "text/markdown"
    assert files[1]["is_image"] is True
    assert all(f["url"] for f in files)
    assert "text" not in files[0]          # people see the file, not its text (that's the agent's view)


def test_the_list_shows_each_notes_files(client, repo, make_issue):
    issue = make_issue()
    a = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    b = _add(client, repo, issue, [], body="No files here").json()["item"]
    items = {i["id"]: i for i in client.get(f"{_iss(repo, issue)}/feedback-items").json()["items"]}
    assert [f["filename"] for f in items[a["id"]]["attachments"]] == ["brief.md"]
    assert items[b["id"]]["attachments"] == []


def test_the_link_is_stored_as_a_feedback_item_source(db, client, repo, make_issue):
    issue = make_issue()
    up = _upload(client, repo)
    it = _add(client, repo, issue, [up["id"]]).json()["item"]
    row = db.query(Attachment).filter(Attachment.id == up["id"]).one()
    assert (row.source_type, str(row.source_id)) == ("feedback_item", it["id"])


def test_a_note_without_files_has_an_empty_list(client, repo, make_issue):
    issue = make_issue()
    assert _add(client, repo, issue).json()["item"]["attachments"] == []


def test_at_most_five_files_per_note(client, db, repo, make_issue):
    issue = make_issue()
    ids = [_upload(client, repo, f"f{i}.md")["id"] for i in range(6)]
    r = _add(client, repo, issue, ids)
    assert r.status_code == 422 and "at most 5" in r.json()["detail"]
    assert db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id).count() == 0   # nothing half-added
    assert _add(client, repo, issue, ids[:5]).status_code == 201


def test_the_same_file_twice_counts_once(client, repo, make_issue):
    issue = make_issue()
    up = _upload(client, repo)
    r = _add(client, repo, issue, [up["id"], up["id"]])
    assert r.status_code == 201 and len(r.json()["item"]["attachments"]) == 1


def test_someone_elses_upload_cant_be_attached(client, repo, make_issue, make_user):
    issue = make_issue()
    up = _upload(client, repo)                       # uploaded by the owner
    other = make_user()
    client.set_user(other)
    r = _add(client, repo, issue, [up["id"]])
    assert r.status_code == 422 and "attach it again" in r.json()["detail"]


def test_a_file_already_on_something_else_cant_be_reused(client, repo, make_issue):
    issue = make_issue()
    up = _upload(client, repo)
    assert _add(client, repo, issue, [up["id"]]).status_code == 201
    r = _add(client, repo, issue, [up["id"]], body="Second note")
    assert r.status_code == 422                      # it already belongs to the first note


def test_an_unknown_or_malformed_id_is_refused(client, repo, make_issue):
    issue = make_issue()
    assert _add(client, repo, issue, ["00000000-0000-0000-0000-000000000000"]).status_code == 422
    assert _add(client, repo, issue, ["not-an-id"]).status_code == 422


def test_a_file_from_another_repository_cant_be_attached(client, db, repo, make_issue, owner):
    from app.models.repository import Repository, RepositoryVisibility
    issue = make_issue()
    other = Repository(owner_id=owner.id, name="elsewhere", visibility=RepositoryVisibility.PRIVATE)
    db.add(other)
    db.flush()
    up = _upload(client, other)
    r = _add(client, repo, issue, [up["id"]])
    assert r.status_code == 422


def test_a_document_or_link_attachment_isnt_a_file(client, db, repo, make_issue, owner):
    issue = make_issue()
    r = client.post(f"{_repo(repo)}/attachments/link", json={"url": "https://example.com/spec", "title": "Spec"})
    assert r.status_code == 200, r.text
    assert _add(client, repo, issue, [r.json()["id"]]).status_code == 422


def test_programs_are_still_refused_at_upload(client, repo):
    r = client.post(f"{_repo(repo)}/attachments", files={"file": ("run.sh", b"#!/bin/sh\n", "text/x-sh")})
    assert r.status_code == 400 and "not allowed" in r.json()["detail"].lower()


# ── what an agent gets ────────────────────────────────────────────────────────────────────────────

def test_an_agent_gets_markdown_as_text_and_other_files_as_links(db, client, repo, make_issue):
    issue = make_issue()
    _add(client, repo, issue, [_upload(client, repo)["id"], _upload(client, repo, "shot.png", PNG, "image/png")["id"]])
    (item,) = feedback.open_for_agent(db, issue)
    md, png = item["attachments"]
    assert md["text"] == MD and md["text_truncated"] is False and md["url"]
    assert "text" not in png and "text_omitted" not in png and png["url"]


def test_get_feedback_over_http_carries_the_files(client, repo, make_issue):
    issue = make_issue()
    _add(client, repo, issue, [_upload(client, repo, "notes.txt", b"line one\nline two\n", "text/plain")["id"]])
    fb = client.get(f"{_iss(repo, issue)}/feedback").json()
    (f,) = fb["feedback_items"][0]["attachments"]
    assert f["filename"] == "notes.txt" and f["text"] == "line one\nline two\n"


def test_a_long_text_file_is_cut_and_says_so(db, client, repo, make_issue):
    issue = make_issue()
    big = ("x" * 99 + "\n") * (feedback.INLINE_TEXT_LIMIT // 100 + 50)       # longer than the cap
    _add(client, repo, issue, [_upload(client, repo, "long.md", big.encode())["id"]])
    (f,) = feedback.open_for_agent(db, issue)[0]["attachments"]
    assert f["text_truncated"] is True and len(f["text"]) == feedback.INLINE_TEXT_LIMIT


def test_a_text_file_over_the_read_limit_is_a_link_only(db, client, repo, make_issue, monkeypatch):
    issue = make_issue()
    monkeypatch.setattr(feedback, "INLINE_TEXT_MAX_FILE_BYTES", 10)
    _add(client, repo, issue, [_upload(client, repo, "huge.md", b"0123456789abcdef")["id"]])
    (f,) = feedback.open_for_agent(db, issue)[0]["attachments"]
    assert f["text_omitted"] is True and "text" not in f and f["url"]


def test_one_answer_never_carries_more_than_the_text_budget(db, client, repo, make_issue, monkeypatch):
    issue = make_issue()
    monkeypatch.setattr(feedback, "INLINE_TEXT_BUDGET", 30)
    monkeypatch.setattr(feedback, "INLINE_TEXT_LIMIT", 20)
    ids = [_upload(client, repo, f"n{i}.md", b"y" * 100)["id"] for i in range(3)]
    _add(client, repo, issue, ids)
    files = feedback.open_for_agent(db, issue)[0]["attachments"]
    assert [len(f.get("text", "")) for f in files] == [20, 10, 0]
    assert files[2]["text_omitted"] is True


def test_a_binary_file_named_md_is_decoded_without_failing(db, client, repo, make_issue):
    issue = make_issue()
    _add(client, repo, issue, [_upload(client, repo, "odd.md", b"ok \xff\xfe end")["id"]])
    (f,) = feedback.open_for_agent(db, issue)[0]["attachments"]
    assert f["text"].startswith("ok ") and f["text"].endswith(" end")


def test_resolved_notes_are_not_in_the_agents_list_so_their_files_arent_read(db, client, repo, make_issue):
    issue = make_issue()
    it = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    r = client.post(f"{_iss(repo, issue)}/feedback-items/{it['id']}/address", json={"status": "addressed"})
    assert r.status_code == 200
    assert feedback.open_for_agent(db, issue) == []
    # …but the card still shows the files of an addressed note
    shown = client.get(f"{_iss(repo, issue)}/feedback-items").json()["items"][0]
    assert [f["filename"] for f in shown["attachments"]] == ["brief.md"]


# ── taking a file off ─────────────────────────────────────────────────────────────────────────────

def test_the_author_can_remove_a_file(db, client, repo, make_issue):
    issue = make_issue()
    a, b = _upload(client, repo), _upload(client, repo, "two.md")
    it = _add(client, repo, issue, [a["id"], b["id"]]).json()["item"]
    r = client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{a['id']}")
    assert r.status_code == 200, r.text
    assert [f["filename"] for f in r.json()["item"]["attachments"]] == ["two.md"]
    row = db.query(Attachment).filter(Attachment.id == a["id"]).one()
    assert row.source_type is None and row.source_id is None        # kept, just not on the note any more


def test_only_the_author_can_remove_a_file(client, repo, make_issue, make_user):
    issue = make_issue()
    up = _upload(client, repo)
    it = _add(client, repo, issue, [up["id"]]).json()["item"]
    client.set_user(make_user())
    r = client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{up['id']}")
    assert r.status_code == 403 and "wrote the note" in r.json()["detail"]


def test_an_agent_cant_remove_a_file(client, repo, make_issue, agent_user):
    issue = make_issue()
    up = _upload(client, repo)
    it = _add(client, repo, issue, [up["id"]]).json()["item"]
    client.set_user(agent_user)
    r = client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{up['id']}")
    assert r.status_code in (403, 422)


def test_a_dealt_with_note_keeps_its_files(client, repo, make_issue):
    issue = make_issue()
    up = _upload(client, repo)
    it = _add(client, repo, issue, [up["id"]]).json()["item"]
    client.post(f"{_iss(repo, issue)}/feedback-items/{it['id']}/address", json={"status": "addressed"})
    r = client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{up['id']}")
    assert r.status_code == 409


def test_removing_a_file_that_isnt_on_the_note_is_a_404(client, repo, make_issue):
    issue = make_issue()
    it = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    stray = _upload(client, repo, "stray.md")
    r = client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{stray['id']}")
    assert r.status_code == 404


def test_a_removed_file_can_be_attached_to_a_new_note(client, repo, make_issue):
    issue = make_issue()
    up = _upload(client, repo)
    it = _add(client, repo, issue, [up["id"]]).json()["item"]
    client.delete(f"{_iss(repo, issue)}/feedback-items/{it['id']}/attachments/{up['id']}")
    r = _add(client, repo, issue, [up["id"]], body="Again, on its own note")
    assert r.status_code == 201 and len(r.json()["item"]["attachments"]) == 1


# ── it doesn't change what a note does ────────────────────────────────────────────────────────────

def test_changing_a_notes_type_or_status_keeps_its_files(client, repo, make_issue):
    issue = make_issue()
    it = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    r = client.patch(f"{_iss(repo, issue)}/feedback-items/{it['id']}", json={"severity": "nit"})
    assert r.status_code == 200 and len(r.json()["item"]["attachments"]) == 1


def test_a_blocker_with_a_file_still_sends_the_work_back_and_keeps_the_file(client, db, repo, make_issue):
    """The send-back path re-uses the note as the reason; its files must survive it."""
    issue = make_issue()
    up = _upload(client, repo)
    r = _add(client, repo, issue, [up["id"]], body="Blocker with a brief", severity="blocker")
    assert r.status_code == 201, r.text
    assert len(r.json()["item"]["attachments"]) == 1
    (item,) = feedback.open_for_agent(db, issue)
    assert item["attachments"][0]["text"] == MD


# ── who sees the remove button ────────────────────────────────────────────────────────────────────

def test_only_the_author_of_an_open_note_is_offered_the_remove_button(client, repo, make_issue, make_user):
    issue = make_issue()
    it = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    plain = _add(client, repo, issue, [], body="No files").json()["item"]
    mine = {i["id"]: i for i in client.get(f"{_iss(repo, issue)}/feedback-items").json()["items"]}
    assert mine[it["id"]]["can_remove_files"] is True
    assert mine[plain["id"]]["can_remove_files"] is False          # nothing to remove
    client.set_user(make_user())
    theirs = {i["id"]: i for i in client.get(f"{_iss(repo, issue)}/feedback-items").json()["items"]}
    assert theirs[it["id"]]["can_remove_files"] is False


def test_the_remove_button_goes_once_the_note_is_dealt_with(client, repo, make_issue):
    issue = make_issue()
    it = _add(client, repo, issue, [_upload(client, repo)["id"]]).json()["item"]
    client.post(f"{_iss(repo, issue)}/feedback-items/{it['id']}/address", json={"status": "wont_fix", "note": "later"})
    shown = client.get(f"{_iss(repo, issue)}/feedback-items").json()["items"][0]
    assert shown["can_remove_files"] is False and len(shown["attachments"]) == 1
