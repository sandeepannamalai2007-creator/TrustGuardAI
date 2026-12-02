"""004_login_lockout_phrase_samples

* students.failed_logins / locked_until - per-account sign-in lockout
* phrase_templates.samples              - timing vectors behind the phrase template,
                                          so accepted step-up attempts can refine it

Revision ID: 004_login_lockout_phrase_samples
Revises: 003_user_credentials
Create Date: 2026-12-02 23:45:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "004_login_lockout_phrase_samples"
down_revision: str | None = "003_user_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch:
        batch.add_column(sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("locked_until", sa.DateTime(), nullable=True))
    with op.batch_alter_table("phrase_templates") as batch:
        batch.add_column(sa.Column("samples", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("phrase_templates") as batch:
        batch.drop_column("samples")
    with op.batch_alter_table("students") as batch:
        batch.drop_column("locked_until")
        batch.drop_column("failed_logins")
