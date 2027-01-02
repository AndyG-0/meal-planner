"""rotate seed user password hash

Revision ID: 6c8e4b2a9d10
Revises: 530f7db47377
Create Date: 2027-01-02 00:00:00.000000

"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.utils.auth import SEED_USERNAME, get_password_hash

# revision identifiers, used by Alembic.
revision: str = "6c8e4b2a9d10"
down_revision: str | None = "530f7db47377"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Replace any existing seed account password hash with a random, discarded one."""
    users = sa.table(
        "users",
        sa.column("username", sa.String(length=50)),
        sa.column("password_hash", sa.String(length=255)),
    )
    op.execute(
        users.update()
        .where(users.c.username == SEED_USERNAME)
        .values(password_hash=get_password_hash(secrets.token_urlsafe(32)))
    )


def downgrade() -> None:
    """Do not restore a known password hash for the seed account."""
