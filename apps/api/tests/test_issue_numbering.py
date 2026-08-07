"""Atomic per-repo issue-number allocation (atlas #420)."""

from app.services.issue_numbering import allocate_issue_number
from app.models.issue import Issue


def test_allocate_is_max_plus_one_and_advances_after_insert(db, repo, owner):
    n1 = allocate_issue_number(db, repo.id)
    assert n1 >= 1

    # Re-allocating without inserting yields the SAME number — no phantom advance,
    # and re-acquiring the advisory lock in the same transaction is safe (re-entrant).
    assert allocate_issue_number(db, repo.id) == n1

    # Insert at n1; the next allocation advances by one.
    db.add(Issue(repository_id=repo.id, number=n1, title="alloc-test", state="open",
                 type="task", priority="normal", author_id=owner.id))
    db.flush()
    assert allocate_issue_number(db, repo.id) == n1 + 1


def test_allocation_is_per_repo(db, repo, owner, make_user):
    from app.models.repository import Repository
    other = Repository(name="alloc-other", owner_id=owner.id, description="")
    db.add(other)
    db.flush()

    n_repo = allocate_issue_number(db, repo.id)
    db.add(Issue(repository_id=repo.id, number=n_repo, title="a", state="open",
                 type="task", priority="normal", author_id=owner.id))
    db.flush()

    # The other repo's numbering is independent — starts at 1 regardless of repo's max.
    assert allocate_issue_number(db, other.id) == 1
