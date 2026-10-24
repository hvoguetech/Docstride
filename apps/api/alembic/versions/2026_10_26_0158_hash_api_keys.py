"""users.api_key — store a SHA-256 digest instead of the plaintext gpc_ key.

Adds ``users.api_key_hint`` (the "gpc_…abcd" display hint, previously derived from the stored
plaintext) and rewrites every existing plaintext key in place as its hex digest. Existing keys keep
working: the auth middleware now hashes the presented key before the lookup. Idempotent — only rows
still holding a ``gpc_`` plaintext value are rewritten (a digest is hex, never ``gpc_``-prefixed).

Downgrade drops the hint column only; the plaintext keys cannot be recovered, so agents must rotate.

Revision ID: 0158
Revises: 0157
"""

from alembic import op
import sqlalchemy as sa


revision = "0158"
down_revision = "0157"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "api_key_hint"):
        op.add_column("users", sa.Column("api_key_hint", sa.String(16), nullable=True))
    op.execute(
        r"""
        UPDATE users
           SET api_key_hint = 'gpc_…' || right(api_key, 4),
               api_key = encode(sha256(convert_to(api_key, 'UTF8')), 'hex')
         WHERE api_key LIKE 'gpc\_%'
        """
    )


def downgrade() -> None:
    if _has_column("users", "api_key_hint"):
        op.drop_column("users", "api_key_hint")
