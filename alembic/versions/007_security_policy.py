"""007_security_policy

security_policy: one row holding the admin-editable security policy as JSON
(thresholds, escalation, step-up and sign-in lockout limits, token lifetime,
retention). Missing values fall back to backend/policy.py defaults.

Revision ID: 007_security_policy
Revises: 006_session_tracking
Create Date: 2026-12-04 10:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "007_security_policy"
down_revision: str | None = "006_session_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "security_policy",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("values_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("updated_by", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("security_policy")
