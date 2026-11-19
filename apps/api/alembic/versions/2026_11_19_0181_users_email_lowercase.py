"""Emails are matched without regard to capitalisation: store them lowercased and enforce it.

``Alice@Acme.com`` and ``alice@acme.com`` are the same address, but the unique index on
``users.email`` compared them as different, so the same person could end up with two accounts.
This lowercases (and trims) every stored email and adds ``ck_users_email_lowercase``
(``email = lower(email)``); with the existing unique index that makes email uniqueness
case-insensitive. The model lowercases on every write (``User._normalize_email``).

If two accounts already share an email in different capitalisation, the upgrade stops and lists
them — merging accounts is a decision for a person, not a migration.

Revision ID: 0181
Revises: 0180
"""

from alembic import op
import sqlalchemy as sa


revision = "0181"
down_revision = "0180"
branch_labels = None
depends_on = None

CK = "ck_users_email_lowercase"


def _has_constraint(name: str) -> bool:
    return op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": name}
    ).first() is not None


def upgrade() -> None:
    bind = op.get_bind()
    clashes = bind.execute(sa.text(
        "SELECT lower(btrim(email)) AS e, string_agg(username, ', ' ORDER BY created_at) AS users "
        "FROM users GROUP BY 1 HAVING count(*) > 1"
    )).fetchall()
    if clashes:
        listed = "; ".join(f"{row.e} ({row.users})" for row in clashes)
        raise RuntimeError(
            "Can't make emails case-insensitive: these accounts share an email in different "
            f"capitalisation — merge or change them first: {listed}"
        )
    bind.execute(sa.text(
        "UPDATE users SET email = lower(btrim(email)) WHERE email <> lower(btrim(email))"
    ))
    if not _has_constraint(CK):
        op.create_check_constraint(op.f(CK), "users", "email = lower(email)")


def downgrade() -> None:
    # Emails stay lowercased — the original capitalisation isn't kept, and lowercase is valid either way.
    if _has_constraint(CK):
        op.drop_constraint(op.f(CK), "users", type_="check")
