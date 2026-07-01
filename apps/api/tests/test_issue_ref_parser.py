"""Qualified issue-reference parser (Phase 0, bead 2p7.1). Pure — no DB."""

from app.services.issue_ref_parser import (
    parse_references, bare_numbers, Ref, QUALIFIED, BEAD, BARE,
)


def _kinds(refs):
    return [r.kind for r in refs]


# ── qualified owner/project#N ────────────────────────────────────────────────

def test_qualified_ref():
    refs = parse_references("fixes marut/atlas#42")
    assert refs == [Ref(kind=QUALIFIED, owner="marut", project="atlas", number=42, raw="marut/atlas#42")]


def test_qualified_with_dotted_project():
    refs = parse_references("done in acme/web.app#7")
    r = refs[0]
    assert r.kind == QUALIFIED and r.owner == "acme" and r.project == "web.app" and r.number == 7


def test_qualified_does_not_also_emit_bare():
    refs = parse_references("marut/atlas#42")
    assert _kinds(refs) == [QUALIFIED]  # not [QUALIFIED, BARE]


# ── bare #N ──────────────────────────────────────────────────────────────────

def test_bare_ref():
    refs = parse_references("closes #7 and #12")
    assert bare_numbers(refs) == {7, 12}
    assert all(r.kind == BARE for r in refs)


def test_bare_dedup():
    refs = parse_references("#42", "see #42 again")
    assert refs == [Ref(kind=BARE, number=42, raw="#42")]


# ── bead marker ──────────────────────────────────────────────────────────────

def test_bead_marker():
    refs = parse_references("implements bd:atlas-s25.3")
    assert refs == [Ref(kind=BEAD, bead_id="atlas-s25.3", raw="bd:atlas-s25.3")]


def test_bare_bead_id_not_parsed_without_marker():
    # A prose-like bead id with no bd: marker must NOT be picked up.
    refs = parse_references("we finished atlas-s25.3 today")
    assert refs == []


# ── URL / noise safety ───────────────────────────────────────────────────────

def test_url_does_not_produce_refs():
    refs = parse_references("see https://github.com/marut/atlas#42 for details")
    # owner preceded by '/', and #42 preceded by a word char → neither qualified nor bare.
    assert bare_numbers(refs) == set()
    assert all(r.kind != QUALIFIED for r in refs)


def test_hash_without_digits_ignored():
    assert parse_references("a #hashtag and C# code") == []


# ── mixed + ordering + empties ───────────────────────────────────────────────

def test_mixed_forms_all_captured():
    refs = parse_references("fix marut/atlas#1", "also bd:atlas-x9 and #2")
    keys = {(r.kind, r.number, r.bead_id) for r in refs}
    assert (QUALIFIED, 1, None) in keys
    assert (BEAD, None, "atlas-x9") in keys
    assert (BARE, 2, None) in keys


def test_empty_and_none_texts():
    assert parse_references(None, "", "   ") == []


def test_qualified_before_bare_ordering():
    refs = parse_references("bare #9 then marut/atlas#3")
    # qualified is collected first per text, so it leads
    assert refs[0].kind == QUALIFIED and refs[0].number == 3
    assert refs[1].kind == BARE and refs[1].number == 9
