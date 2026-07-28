"""Tests for the deterministic spec body parser: pure parsing (no DB) + the DB-backed
persistence path (structure_from_body → persist_extraction). DB tests run against the shared
dev Postgres via conftest fixtures and skip cleanly when it's unreachable."""
from __future__ import annotations

from app.models.document import (
    AcceptanceCriterion,
    ACStatus,
    DocumentRevision,
    SpecSection,
)
from app.services.spec_body_parse import parse_body_to_structure, structure_from_body


def test_headings_become_sections_and_ac_lines_become_criteria():
    body = """# My Spec

## Goals
Some prose, no criteria here.

## Acceptance criteria
- AC: The endpoint returns 200 on success.
- AC: A missing id returns 404.

## Security
AC: Waive is human-only and records a reason.
"""
    parsed = parse_body_to_structure("My Spec", body)
    titles = [s["title"] for s in parsed["sections"]]

    # Only sections with >=1 AC are emitted; "Goals" (prose only) is not, and the level-1
    # doc title is never a section.
    assert "Acceptance criteria" in titles
    assert "Security" in titles
    assert "Goals" not in titles
    assert "My Spec" not in titles

    ac_sec = next(s for s in parsed["sections"] if s["title"] == "Acceptance criteria")
    descs = [ac["description"] for ac in ac_sec["acceptance_criteria"]]
    assert descs == ["The endpoint returns 200 on success.", "A missing id returns 404."]

    # Every AC's source_span is a verbatim substring of the body → persist_extraction's
    # span-verification will accept it.
    for section in parsed["sections"]:
        for ac in section["acceptance_criteria"]:
            assert ac["source_span"] in body

    # Category inferred from keywords ("waive"/"human-only" → security).
    sec = next(s for s in parsed["sections"] if s["title"] == "Security")
    assert sec["acceptance_criteria"][0]["category"] == "security"


def test_bullets_only_count_under_an_ac_heading():
    body = """## Overview
- just a normal bullet, not a criterion

## Acceptance Criteria
- The system logs each request.
"""
    parsed = parse_body_to_structure("x", body)
    titles = [s["title"] for s in parsed["sections"]]
    assert "Overview" not in titles          # its bullet is not treated as an AC
    assert titles == ["Acceptance Criteria"]
    ac = parsed["sections"][0]["acceptance_criteria"][0]
    assert ac["description"] == "The system logs each request."
    assert ac["category"] == "functional"


def test_no_detectable_acs_yields_empty_structure():
    parsed = parse_body_to_structure("x", "## Intro\nJust prose, nothing to extract.\n")
    assert parsed["sections"] == []


def test_ac_ref_prefix_is_stripped_from_description():
    body = "## Acceptance criteria\n- AC-3: The job retries on a transient error.\n"
    parsed = parse_body_to_structure("x", body)
    ac = parsed["sections"][0]["acceptance_criteria"][0]
    assert ac["description"] == "The job retries on a transient error."


def test_bold_inline_ac_line():
    """spec_writer emits `**AC-1** (verifies FR-1): …`; the parser must recognize that bold-inline
    form (optional ** markers + optional parenthetical), anywhere in a section — not only under an
    'Acceptance criteria' heading (atlas #366)."""
    body = (
        "## Requirements\n"
        "**AC-1** (verifies FR-1): Given a valid request, when it succeeds, then it returns 200.\n\n"
        "## Acceptance Criteria\n"
        "**AC-2**: A missing id returns a 404 response to the caller.\n"
    )
    parsed = parse_body_to_structure("x", body)

    # Both sections are emitted because each has a detected AC (the level-1 rule is unrelated here);
    # the FR-1 bullet is NOT mistaken for an AC.
    assert [s["title"] for s in parsed["sections"]] == ["Requirements", "Acceptance Criteria"]

    all_descs = [ac["description"] for s in parsed["sections"] for ac in s["acceptance_criteria"]]
    assert all_descs == [
        "Given a valid request, when it succeeds, then it returns 200.",
        "A missing id returns a 404 response to the caller.",
    ]

    # The bold markers / parenthetical are dropped from the description, but source_span stays
    # verbatim so persist_extraction's span-verification still passes.
    for section in parsed["sections"]:
        for ac in section["acceptance_criteria"]:
            assert ac["source_span"] in body


def test_plain_ac_line_still_matches_after_bold_extension():
    """Regression: extending the regex for bold-inline must not break the plain `AC:` / bullet form."""
    body = "## Acceptance criteria\n- AC: The endpoint returns 200 on success.\nAC-2: A retry happens.\n"
    parsed = parse_body_to_structure("x", body)
    descs = [ac["description"] for ac in parsed["sections"][0]["acceptance_criteria"]]
    assert descs == ["The endpoint returns 200 on success.", "A retry happens."]


# ── DB-backed persistence path ──────────────────────────────────────────────

def test_structure_from_body_persists_draft_sections_and_acs(db, make_spec_doc):
    doc = make_spec_doc()  # draft, unlocked, revision with empty content
    rev = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == doc.current_revision_id)
        .first()
    )
    rev.content_text = (
        "## Goals\nPure prose, no criteria.\n\n"
        "## Acceptance criteria\n"
        "- AC: The endpoint returns 200 on success.\n"
        "- AC: A missing id returns 404.\n"
    )
    db.flush()

    result = structure_from_body(db, doc)
    db.flush()
    assert result["acs_created"] == 2

    sections = db.query(SpecSection).filter(SpecSection.document_id == doc.id).all()
    assert [s.title for s in sections] == ["Acceptance criteria"]  # "Goals" had no ACs
    acs = (
        db.query(AcceptanceCriterion)
        .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
        .filter(SpecSection.document_id == doc.id)
        .all()
    )
    assert len(acs) == 2
    assert all(ac.status == ACStatus.not_met for ac in acs)  # drafts — human never bypassed

    # Idempotent: re-running the same body creates nothing new.
    assert structure_from_body(db, doc)["acs_created"] == 0


def test_dedupe_acceptance_criteria_drops_repeats():
    """A writer/refiner re-emitting an AC (same AC-N, or same text under a new ref) is de-duped;
    prose mentions and unique ACs are preserved (atlas #263)."""
    from app.services.spec_body_parse import dedupe_acceptance_criteria
    md = "\n".join([
        "## Acceptance Criteria",
        "**AC-1** (verifies FR-1): Given X When Y Then Z",
        "**AC-2** (verifies FR-2): Something else happens",
        "**AC-1** (verifies FR-1): Given X When Y Then Z",   # exact duplicate — same ref
        "**AC-3** (verifies FR-3): Something else happens",  # same text as AC-2, different ref
        "See AC-1 for the full flow.",                       # prose mention — must be untouched
    ])
    out = dedupe_acceptance_criteria(md).splitlines()
    assert out.count("**AC-1** (verifies FR-1): Given X When Y Then Z") == 1
    assert "**AC-2** (verifies FR-2): Something else happens" in out
    assert not any(l.lstrip().upper().startswith("**AC-3**") or l.lstrip().upper().startswith("AC-3")
                   for l in out)  # dup-by-description removed
    assert "See AC-1 for the full flow." in out


def test_dedupe_acceptance_criteria_noop_when_unique():
    from app.services.spec_body_parse import dedupe_acceptance_criteria
    md = "## Acceptance Criteria\n**AC-1**: alpha\n**AC-2**: beta\n"
    assert dedupe_acceptance_criteria(md) == md


def test_reparse_prunes_stale_draft_acs_but_keeps_confirmed(db, make_spec_doc):
    """Re-parse drift fix (atlas #263): on re-extract, an auto-drafted criterion whose text left the
    body is pruned — but a human-confirmed (met) one survives even when it drifts out."""
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = (
        "## Acceptance criteria\n"
        "- AC: The endpoint returns 200 on success.\n"
        "- AC: A missing id returns 404.\n"
    )
    db.flush()
    assert structure_from_body(db, doc)["acs_created"] == 2

    def descs():
        rows = (db.query(AcceptanceCriterion)
                .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
                .filter(SpecSection.document_id == doc.id).all())
        return [a.description for a in rows], rows

    _, rows = descs()
    confirmed = next(a for a in rows if "404" in a.description)
    confirmed.status = ACStatus.met            # human confirms this one → must be preserved
    db.flush()

    # New revision: reword the 200 criterion (new text) and drop BOTH originals from the body.
    rev.content_text = (
        "## Acceptance criteria\n"
        "- AC: The endpoint responds with a 200 status when the request is valid.\n"
    )
    db.flush()
    res = structure_from_body(db, doc)
    db.flush()

    d, _ = descs()
    assert not any("returns 200 on success" in x for x in d)      # stale draft pruned
    assert any("responds with a 200 status" in x for x in d)      # reworded one added
    assert any("404" in x for x in d)                             # human-confirmed one preserved
    assert res.get("pruned", 0) >= 1
