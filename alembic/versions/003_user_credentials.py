"""003_user_credentials

Adds per-user credentials: a password for login and a personal step-up PIN
(both scrypt hashes) to the students table.

Revision ID: 003_user_credentials
Revises: 002_personal_verifier
Create Date: 2026-12-02 23:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "003_user_credentials"
down_revision: str | None = "002_personal_verifier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch:
        batch.add_column(sa.Column("password_hash", sa.String(), nullable=True))
        batch.add_column(sa.Column("pin_hash", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("students") as batch:
        batch.drop_column("pin_hash")
        batch.drop_column("password_hash")
