"""005_account_review_lock

* students.review_locked_at / review_lock_reason - a session lock (bot typing,
  repeated low trust, failed step-ups, admin lock) now also locks the account,
  so signing in again can't start a fresh NORMAL session. Only an admin clears it.

Revision ID: 005_account_review_lock
Revises: 004_login_lockout_phrase_samples
Create Date: 2026-12-04 09:40:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "005_account_review_lock"
down_revision: str | None = "004_login_lockout_phrase_samples"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch:
        batch.add_column(sa.Column("review_locked_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("review_lock_reason", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("students") as batch:
        batch.drop_column("review_lock_reason")
        batch.drop_column("review_locked_at")
