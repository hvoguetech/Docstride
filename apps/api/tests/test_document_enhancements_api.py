"""Enhancement (change-request) API on a document — repo-scoped surface (atlas #110).

Covers the promise end to end: filing a change against the master copy instead of forking a version,
having the API tell you whether it touches an existing section, accepting it into the ONE master as a
single new revision, and reading that master back with its links to the enhancements that authored it.
"""

import pytest

from app.models.document import Document, DocumentEnhancement, DocumentRevision

MASTER = (
    "# Payments Spec\n\n"
    "## Overview\n"
    "We take card payments.\n\n"
    "## Requirements\n"
    "- Charge a card\n\n"
    "## Risks\n"
    "Chargebacks.\n"
)


@pytest.fixture()
def doc(db, repo, owner):
    d = Document(repository_id=repo.id, title="Payments Spec", author_id=owner.id)
    db.add(d)
    db.flush()
    rev = DocumentRevision(
        document_id=d.id, revision_number=1, editor_id=owner.id, title="Payments Spec",
        content_json={"type": "doc", "format": "markdown", "source": MASTER},
        content_html="", content_text=MASTER,
    )
    db.add(rev)
    db.flush()
    d.current_revision_id = rev.id
    db.flush()
    return d


def _url(owner, repo, doc, suffix=""):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/enhancements{suffix}"


def _master_url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/master"


# ── filing ───────────────────────────────────────────────────────────────────


def test_additive_enhancement_is_filed_without_touching_the_master(client, owner, repo, doc, db):
    r = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Screen every charge over $500.",
        "body": "Chargeback rate is climbing."})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["ref"] == "E-1"
    assert e["status"] == "open"
    assert e["kind"] == "additive"
    assert e["touches_existing"] is False
    assert e["added_keys"] == ["fraud checks"]
    # The master is untouched — no new revision, same content.
    db.refresh(doc)
    assert db.query(DocumentRevision).filter(
        DocumentRevision.document_id == doc.id).count() == 1


def test_enhancement_on_an_existing_section_is_identified_as_such(client, owner, repo, doc):
    r = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "We take card AND wallet payments.",
        "target_section": "## Overview"})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["kind"] == "modifying"
    assert e["touches_existing"] is True
    assert e["modified_keys"] == ["overview"]
    assert e["target_section_key"] == "overview"
    entry = next(s for s in e["impact"] if s["key"] == "overview")
    assert entry["status"] == "modified"
    assert "We take card payments." in entry["master_excerpt"]


def test_targeting_a_section_the_master_does_not_have_is_rejected(client, owner, repo, doc):
    r = client.post(_url(owner, repo, doc), json={
        "title": "x", "proposed_text": "y", "target_section": "Nonexistent"})
    assert r.status_code == 400
    assert "Nonexistent" in r.json()["detail"]


def test_an_empty_enhancement_is_rejected(client, owner, repo, doc):
    assert client.post(_url(owner, repo, doc), json={
        "title": "Nothing", "proposed_text": "   "}).status_code == 400


def test_numbers_are_sequential_per_document(client, owner, repo, doc):
    refs = [client.post(_url(owner, repo, doc), json={
        "title": f"E{i}", "proposed_text": f"## Section {i}\nbody"}).json()["ref"] for i in range(3)]
    assert refs == ["E-1", "E-2", "E-3"]


def test_preview_classifies_without_creating_anything(client, owner, repo, doc, db):
    r = client.post(_url(owner, repo, doc, "/preview"), json={
        "title": "Wallets", "proposed_text": "Wallets too.", "target_section": "overview"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "modifying"
    assert r.json()["normalized_text"].startswith("## Overview\n")
    assert db.query(DocumentEnhancement).filter(
        DocumentEnhancement.document_id == doc.id).count() == 0


# ── listing + editing ────────────────────────────────────────────────────────


def test_list_is_newest_first_and_filterable_by_status(client, owner, repo, doc):
    a = client.post(_url(owner, repo, doc), json={"title": "A", "proposed_text": "## A\nx"}).json()
    b = client.post(_url(owner, repo, doc), json={"title": "B", "proposed_text": "## B\ny"}).json()
    assert [e["ref"] for e in client.get(_url(owner, repo, doc)).json()] == [b["ref"], a["ref"]]

    client.post(_url(owner, repo, doc, f"/{a['id']}/reject"), json={"note": "not now"})
    open_only = client.get(_url(owner, repo, doc) + "?status=open").json()
    assert [e["ref"] for e in open_only] == [b["ref"]]
    assert client.get(_url(owner, repo, doc) + "?status=bogus").status_code == 400


def test_editing_reclassifies_the_impact(client, owner, repo, doc):
    e = client.post(_url(owner, repo, doc), json={
        "title": "New bit", "proposed_text": "## Fraud checks\nScreen charges."}).json()
    assert e["kind"] == "additive"
    r = client.patch(_url(owner, repo, doc, f"/{e['id']}"), json={
        "proposed_text": "## Overview\nRewritten."})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "modifying"
    assert r.json()["modified_keys"] == ["overview"]


def test_a_decided_enhancement_cannot_be_edited(client, owner, repo, doc):
    e = client.post(_url(owner, repo, doc), json={"title": "A", "proposed_text": "## A\nx"}).json()
    client.post(_url(owner, repo, doc, f"/{e['id']}/reject"))
    r = client.patch(_url(owner, repo, doc, f"/{e['id']}"), json={"title": "B"})
    assert r.status_code == 409


# ── accepting: the master copy moves, once ───────────────────────────────────


def test_accepting_merges_into_the_single_master_as_one_revision(client, owner, repo, doc, db):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "We take card AND wallet payments.",
        "target_section": "overview"}).json()
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"), json={"note": "agreed"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted"
    assert r.json()["applied_revision_number"] == 2

    db.refresh(doc)
    revs = db.query(DocumentRevision).filter(
        DocumentRevision.document_id == doc.id).order_by(DocumentRevision.revision_number).all()
    assert len(revs) == 2                       # exactly one new revision, no fork
    assert doc.current_revision_id == revs[1].id
    assert revs[1].summary.startswith("E-1: Wallets")
    body = revs[1].content_text
    assert "wallet payments" in body
    assert "We take card payments." not in body
    assert "- Charge a card" in body and "Chargebacks." in body   # untouched sections survive


def test_accepting_an_additive_enhancement_appends_and_keeps_order(client, owner, repo, doc, db):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Screen every charge."}).json()
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200
    db.refresh(doc)
    body = db.query(DocumentRevision).filter(
        DocumentRevision.id == doc.current_revision_id).first().content_text
    assert body.index("## Overview") < body.index("## Risks") < body.index("## Fraud checks")


def test_accepting_twice_is_refused(client, owner, repo, doc):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud", "proposed_text": "## Fraud checks\nScreen."}).json()
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 409


def test_accepting_a_no_op_is_refused(client, owner, repo, doc):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Same", "proposed_text": "## Risks\nChargebacks."}).json()
    assert e["kind"] == "no_change"
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"))
    assert r.status_code == 409
    assert "already say" in r.json()["detail"]


def test_a_locked_master_refuses_the_merge(client, owner, repo, doc, db):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud", "proposed_text": "## Fraud checks\nScreen."}).json()
    doc.is_locked = True
    db.flush()
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"))
    assert r.status_code == 423
    assert "unlock" in r.json()["detail"].lower()


def test_drift_blocks_a_stale_proposal_until_forced(client, owner, repo, doc, db):
    stale = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "Wallets too.", "target_section": "overview"}).json()
    # Someone else rewrites the same section first.
    other = client.post(_url(owner, repo, doc), json={
        "title": "Cards only", "proposed_text": "Cards only, for now.",
        "target_section": "overview"}).json()
    assert client.post(_url(owner, repo, doc, f"/{other['id']}/accept")).status_code == 200

    assert client.get(_url(owner, repo, doc, f"/{stale['id']}")).json()["is_stale"] is True
    blocked = client.post(_url(owner, repo, doc, f"/{stale['id']}/accept"))
    assert blocked.status_code == 409
    assert "overview" in blocked.json()["detail"]

    forced = client.post(_url(owner, repo, doc, f"/{stale['id']}/accept"), json={"force": True})
    assert forced.status_code == 200
    db.refresh(doc)
    assert "Wallets too." in db.query(DocumentRevision).filter(
        DocumentRevision.id == doc.current_revision_id).first().content_text


def test_removing_a_section_is_modifying_and_drops_it_on_accept(client, owner, repo, doc, db):
    e = client.post(_url(owner, repo, doc), json={
        "title": "Drop risks", "proposed_text": "", "removed_sections": ["risks"]}).json()
    assert e["kind"] == "modifying"
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200
    db.refresh(doc)
    body = db.query(DocumentRevision).filter(
        DocumentRevision.id == doc.current_revision_id).first().content_text
    assert "Chargebacks." not in body and "## Overview" in body


# ── rejecting / withdrawing leave the master alone ───────────────────────────


def test_rejecting_keeps_the_record_and_the_master(client, owner, repo, doc, db):
    e = client.post(_url(owner, repo, doc), json={
        "title": "No", "proposed_text": "## Overview\nRewritten."}).json()
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/reject"), json={"note": "out of scope"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert r.json()["decision_note"] == "out of scope"
    assert r.json()["impact"]                       # the impact is frozen as decided
    db.refresh(doc)
    assert db.query(DocumentRevision).filter(DocumentRevision.document_id == doc.id).count() == 1


def test_only_the_author_may_withdraw(client, owner, repo, doc, make_user):
    e = client.post(_url(owner, repo, doc), json={"title": "Mine", "proposed_text": "## A\nx"}).json()
    other = make_user()
    client.set_user(other)
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/withdraw")).status_code == 403
    client.set_user(owner)
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/withdraw")).json()["status"] == "withdrawn"


# ── the master copy and its links ────────────────────────────────────────────


def test_master_copy_links_sections_to_the_enhancements_that_authored_them(client, owner, repo, doc):
    e1 = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "Wallets too.", "target_section": "overview"}).json()
    client.post(_url(owner, repo, doc, f"/{e1['id']}/accept"))
    e2 = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Screen every charge."}).json()
    client.post(_url(owner, repo, doc, f"/{e2['id']}/accept"))
    client.post(_url(owner, repo, doc), json={"title": "Pending", "proposed_text": "## Later\nTBD."})

    m = client.get(_master_url(owner, repo, doc)).json()
    assert m["revision_number"] == 3          # one master, two accepted merges
    assert m["accepted_count"] == 2 and m["open_count"] == 1
    by_key = {s["key"]: s for s in m["sections"]}
    assert [x["ref"] for x in by_key["overview"]["enhancements"]] == ["E-1"]
    assert [x["ref"] for x in by_key["fraud checks"]["enhancements"]] == ["E-2"]
    assert by_key["requirements"]["enhancements"] == []
    assert "## Later" not in m["content_text"]   # an open proposal is NOT in the master
    assert m["unanchored_enhancements"] == []


def test_master_copy_of_an_untouched_document_is_just_its_sections(client, owner, repo, doc):
    m = client.get(_master_url(owner, repo, doc)).json()
    assert [s["heading"] for s in m["sections"]] == [
        "Payments Spec", "Overview", "Requirements", "Risks"]
    assert all(s["enhancements"] == [] for s in m["sections"])
    assert m["accepted_count"] == 0


def test_master_reports_an_enhancement_whose_section_was_later_removed(client, owner, repo, doc):
    e1 = client.post(_url(owner, repo, doc), json={
        "title": "Risk rework", "proposed_text": "Chargebacks and fraud.",
        "target_section": "risks"}).json()
    client.post(_url(owner, repo, doc, f"/{e1['id']}/accept"))
    e2 = client.post(_url(owner, repo, doc), json={
        "title": "Drop risks", "proposed_text": "", "removed_sections": ["risks"]}).json()
    client.post(_url(owner, repo, doc, f"/{e2['id']}/accept"))

    m = client.get(_master_url(owner, repo, doc)).json()
    assert [x["ref"] for x in m["unanchored_enhancements"]] == ["E-1"]


def test_enhancements_of_another_document_are_not_visible(client, owner, repo, doc, db):
    other = Document(repository_id=repo.id, title="Other", author_id=owner.id)
    db.add(other)
    db.flush()
    e = client.post(_url(owner, repo, doc), json={"title": "A", "proposed_text": "## A\nx"}).json()
    assert client.get(_url(owner, repo, other)).json() == []
    assert client.get(_url(owner, repo, other, f"/{e['id']}")).status_code == 404


# ── who may merge into the master (governance guards) ────────────────────────
#
# Several sessions — people and agents — work the same document at once, so filing is deliberately
# cheap and merging deliberately is not. These cover the asymmetry.


@pytest.fixture()
def grant(db, doc):
    """Give a user a viewer/editor share on the document (the non-repo-member path into edit rights)."""
    from app.models.document_share import DocumentShare

    def _grant(user, role: str):
        db.add(DocumentShare(document_id=doc.id, user_id=user.id, role=role))
        db.flush()
        return user

    return _grant


def _revision_count(db, doc) -> int:
    return db.query(DocumentRevision).filter(DocumentRevision.document_id == doc.id).count()


def test_an_agent_may_file_an_enhancement(client, owner, repo, doc, agent_user):
    """Agents are collaborators — they propose freely, because proposing changes nothing."""
    client.set_user(agent_user)
    r = client.post(_url(owner, repo, doc), json={
        "title": "Idempotency keys", "proposed_text": "Every charge takes an idempotency key."})
    assert r.status_code == 201, r.text
    assert r.json()["author_username"] == agent_user.username


def test_an_agent_may_not_merge_into_the_master(client, owner, repo, doc, agent_user, grant, db):
    """The accountability gate. The agent is deliberately given EDIT rights here — otherwise it would
    be turned away by the access gate and this would prove nothing about being an agent."""
    grant(agent_user, "editor")
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud", "proposed_text": "## Fraud checks\nScreen."}).json()
    client.set_user(agent_user)
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"))
    assert r.status_code == 403
    assert "human" in r.json()["detail"].lower()
    assert _revision_count(db, doc) == 1          # master untouched


def test_a_read_only_grantee_cannot_merge(client, owner, repo, doc, make_user, grant, db):
    """Gap this closes: read access used to be enough to accept on the repo-scoped path."""
    viewer = grant(make_user(), "viewer")
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud", "proposed_text": "## Fraud checks\nScreen."}).json()
    client.set_user(viewer)
    assert client.get(_url(owner, repo, doc)).status_code == 200      # can still read + propose
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"))
    assert r.status_code == 403
    assert _revision_count(db, doc) == 1


def test_an_editor_cannot_accept_their_own_rewrite_of_existing_text(
    client, owner, repo, doc, make_user, grant, db,
):
    editor = grant(make_user(), "editor")
    client.set_user(editor)
    e = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "Wallets too.", "target_section": "overview"}).json()
    assert e["kind"] == "modifying"
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"))
    assert r.status_code == 403
    assert "you filed it" in r.json()["detail"]
    assert _revision_count(db, doc) == 1

    # …but someone else with edit rights can land it. Here, the document's owner.
    client.set_user(owner)
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200
    assert _revision_count(db, doc) == 2


def test_an_editor_may_self_accept_a_purely_additive_proposal(client, owner, repo, doc, make_user, grant):
    """Additive proposals take nothing away, so blocking self-accept would only stall the common case."""
    editor = grant(make_user(), "editor")
    client.set_user(editor)
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Screen every charge."}).json()
    assert e["kind"] == "additive"
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200


def test_the_document_owner_may_self_accept_their_own_rewrite(client, owner, repo, doc, db):
    """On their own document the owner is the final authority — otherwise a single-author document
    could never take a rewrite at all."""
    e = client.post(_url(owner, repo, doc), json={
        "title": "Wallets", "proposed_text": "Wallets too.", "target_section": "overview"}).json()
    assert e["kind"] == "modifying"
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/accept")).status_code == 200
    assert _revision_count(db, doc) == 2


def test_self_approval_is_judged_on_the_current_master_not_the_stored_verdict(
    client, owner, repo, doc, make_user, grant,
):
    """An additive proposal can become a rewrite if the master grows that section meanwhile. The guard
    re-classifies at accept time so that path can't be used to self-merge a rewrite."""
    editor = grant(make_user(), "editor")
    client.set_user(editor)
    e = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Screen every charge."}).json()
    assert e["kind"] == "additive"

    # The owner lands the same section first — the pending proposal now collides with it.
    client.set_user(owner)
    other = client.post(_url(owner, repo, doc), json={
        "title": "Fraud checks", "proposed_text": "Manual review only."}).json()
    assert client.post(_url(owner, repo, doc, f"/{other['id']}/accept")).status_code == 200

    client.set_user(editor)
    r = client.post(_url(owner, repo, doc, f"/{e['id']}/accept"), json={"force": True})
    assert r.status_code == 403
    assert "you filed it" in r.json()["detail"]


def test_only_the_author_may_edit_a_pending_proposal(client, owner, repo, doc, make_user, grant):
    """Nobody rewrites someone else's proposal — an approver must decide on what its author wrote."""
    editor = grant(make_user(), "editor")
    e = client.post(_url(owner, repo, doc), json={
        "title": "Mine", "proposed_text": "## Fraud checks\nScreen."}).json()
    client.set_user(editor)
    r = client.patch(_url(owner, repo, doc, f"/{e['id']}"), json={
        "proposed_text": "## Fraud checks\nSomething the author never wrote."})
    assert r.status_code == 403
    assert "author" in r.json()["detail"].lower()
    # Rejecting it is the legitimate move instead.
    assert client.post(_url(owner, repo, doc, f"/{e['id']}/reject")).status_code == 200
