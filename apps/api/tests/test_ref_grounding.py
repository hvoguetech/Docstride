"""Attached workspace docs must ground the spec run (verification of the '+ menu' imported-doc-ref).
_link_reference_docs previously dropped any doc not in the repo — so an imported connector item /
workspace doc never reached the writer. Fix: a workspace-sibling doc is included (context-only)."""
from app.api.spec_studio import _link_reference_docs
from app.models.document import Document


def test_link_includes_workspace_sibling(db, repo, owner, support_ws, make_spec_doc):
    repo.workspace_id = support_ws.id   # put the repo in a workspace
    db.flush()
    target = make_spec_doc()            # the spec being generated (in repo)
    repo_ref = make_spec_doc()          # a same-repo reference
    sibling = Document(workspace_id=support_ws.id, repository_id=None,
                       title="Imported Jira PROJ-1", author_id=owner.id)
    db.add(sibling); db.flush()
    ids = _link_reference_docs(db, repo, target, [str(repo_ref.id), str(sibling.id)],
                               allowed_repo_ids=[repo.id])
    assert str(repo_ref.id) in ids      # same-repo ref (unchanged)
    assert str(sibling.id) in ids       # workspace-sibling now grounds the run (the fix)


def test_link_excludes_foreign_doc(db, repo, owner, support_ws, make_spec_doc):
    repo.workspace_id = support_ws.id
    db.flush()
    target = make_spec_doc()
    foreign = Document(workspace_id=None, repository_id=None, title="Foreign", author_id=owner.id)
    db.add(foreign); db.flush()
    ids = _link_reference_docs(db, repo, target, [str(foreign.id)], allowed_repo_ids=[repo.id])
    assert str(foreign.id) not in ids   # neither in the repo nor the workspace → dropped
