"""Workspace-scoped reference resolver (Phase 1, bead 2p7.2).

Resolves parsed refs → platform issues, authorized to the installation's workspace.
"""

import uuid

import pytest

from app.models.workspace import Workspace
from app.models.issue import Issue, IssueState
from app.services import issue_ref_linker as linker
from app.services.issue_ref_parser import Ref, QUALIFIED, BEAD, BARE


def _ws(db, owner):
    ws = Workspace(name=f"WS {uuid.uuid4().hex[:6]}", slug=f"ws-{uuid.uuid4().hex[:6]}", owner_id=owner.id)
    db.add(ws)
    db.flush()
    return ws


def _issue(db, repo, owner, number, external_ref=None):
    iss = Issue(repository_id=repo.id, number=number, title=f"issue {number}",
                author_id=owner.id, state=IssueState.OPEN, external_ref=external_ref)
    db.add(iss)
    db.flush()
    return iss


# ── qualified owner/project#N ────────────────────────────────────────────────

def test_qualified_resolves_within_workspace(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    db.flush()
    iss = _issue(db, repo, owner, 42)
    ref = Ref(kind=QUALIFIED, owner=owner.username, project=repo.name, number=42)
    got = linker.resolve_refs(db, [ref], workspace_id=ws.id)
    assert [i.id for i in got] == [iss.id]


def test_qualified_rejected_cross_workspace(db, repo, owner):
    """A project in workspace A must not resolve when the installation is workspace B."""
    ws_a = _ws(db, owner)
    ws_b = _ws(db, owner)
    repo.workspace_id = ws_a.id
    db.flush()
    _issue(db, repo, owner, 42)
    ref = Ref(kind=QUALIFIED, owner=owner.username, project=repo.name, number=42)
    got = linker.resolve_refs(db, [ref], workspace_id=ws_b.id)  # wrong workspace
    assert got == []


def test_qualified_unknown_project(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    db.flush()
    ref = Ref(kind=QUALIFIED, owner=owner.username, project="nope", number=1)
    assert linker.resolve_refs(db, [ref], workspace_id=ws.id) == []


# ── bead id via external_ref ─────────────────────────────────────────────────

def test_bead_resolves_by_external_ref(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    db.flush()
    iss = _issue(db, repo, owner, 7, external_ref="atlas-s25.3")
    ref = Ref(kind=BEAD, bead_id="atlas-s25.3")
    got = linker.resolve_refs(db, [ref], workspace_id=ws.id)
    assert [i.id for i in got] == [iss.id]


def test_bead_rejected_cross_workspace(db, repo, owner):
    ws_a = _ws(db, owner)
    ws_b = _ws(db, owner)
    repo.workspace_id = ws_a.id
    db.flush()
    _issue(db, repo, owner, 7, external_ref="atlas-s25.3")
    got = linker.resolve_refs(db, [Ref(kind=BEAD, bead_id="atlas-s25.3")], workspace_id=ws_b.id)
    assert got == []


# ── bare #N: only for a uniquely bound source repo ───────────────────────────

def test_bare_resolves_when_source_repo_uniquely_bound(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    repo.github_owner, repo.github_repo = "gh-org", "gh-repo"
    db.flush()
    iss = _issue(db, repo, owner, 5)
    got = linker.resolve_refs(db, [Ref(kind=BARE, number=5)],
                              workspace_id=ws.id, source_owner="gh-org", source_repo="gh-repo")
    assert [i.id for i in got] == [iss.id]


def test_bare_dropped_without_source_binding(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    db.flush()
    _issue(db, repo, owner, 5)
    # no source_owner/source_repo → bare is ambiguous → dropped
    assert linker.resolve_refs(db, [Ref(kind=BARE, number=5)], workspace_id=ws.id) == []


def test_bare_dropped_when_source_binds_multiple_projects(db, repo, owner, make_user):
    ws = _ws(db, owner)
    from app.models.repository import Repository, RepositoryVisibility
    repo.workspace_id = ws.id
    repo.github_owner, repo.github_repo = "gh-org", "gh-repo"
    other = Repository(owner_id=owner.id, name=f"r-{uuid.uuid4().hex[:6]}",
                       visibility=RepositoryVisibility.PRIVATE, workspace_id=ws.id,
                       github_owner="gh-org", github_repo="gh-repo")
    db.add(other)
    db.flush()
    _issue(db, repo, owner, 5)
    got = linker.resolve_refs(db, [Ref(kind=BARE, number=5)],
                              workspace_id=ws.id, source_owner="gh-org", source_repo="gh-repo")
    assert got == []  # two projects claim the same source repo → ambiguous


# ── convenience + dedup ──────────────────────────────────────────────────────

def test_resolve_from_text_and_dedup(db, repo, owner):
    ws = _ws(db, owner)
    repo.workspace_id = ws.id
    db.flush()
    iss = _issue(db, repo, owner, 42)
    text = f"fixes {owner.username}/{repo.name}#42 (also {owner.username}/{repo.name}#42)"
    got = linker.resolve_from_text(db, text, workspace_id=ws.id)
    assert [i.id for i in got] == [iss.id]  # de-duplicated to one issue


def test_no_workspace_returns_empty(db):
    assert linker.resolve_refs(db, [Ref(kind=BARE, number=1)], workspace_id=None) == []


def test_bare_resolves_via_repository_github_link(db, repo, owner):
    """Phase 3: a project bound to a source repo via a link row (not the 1:1 column)
    still resolves bare #N."""
    from app.models.repository_github_link import RepositoryGitHubLink
    ws = _ws(db, owner)
    repo.workspace_id = ws.id  # no github_owner/github_repo column set
    db.flush()
    db.add(RepositoryGitHubLink(repository_id=repo.id, github_owner="extra-org", github_repo="extra-repo"))
    db.flush()
    iss = _issue(db, repo, owner, 9)
    got = linker.resolve_refs(db, [Ref(kind=BARE, number=9)], workspace_id=ws.id,
                              source_owner="extra-org", source_repo="extra-repo")
    assert [i.id for i in got] == [iss.id]
