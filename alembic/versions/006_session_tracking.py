"""006_session_tracking

exam_sessions gets the live summary the proctor dashboard reads, so the admin API
never has to scan the short-lived session store (Redis / SQLite):

* session_uuid       - the public session ID used by the API
* user_agent         - browser string at sign-in (shown as the device)
* security_state     - NORMAL / SUSPICIOUS / HIGH_RISK / LOCKED
* last_trust_score, low_windows, last_seen_at
* last_explanations  - JSON list: why the latest window scored as it did

Revision ID: 006_session_tracking
Revises: 005_account_review_lock
Create Date: 2026-12-04 10:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "006_session_tracking"
down_revision: str | None = "005_account_review_lock"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("exam_sessions") as batch:
        batch.add_column(sa.Column("session_uuid", sa.String(64), nullable=True))
        batch.add_column(sa.Column("user_agent", sa.String(200), nullable=True))
        batch.add_column(sa.Column("security_state", sa.String(16), nullable=False, server_default="NORMAL"))
        batch.add_column(sa.Column("last_trust_score", sa.Float(), nullable=True))
        batch.add_column(sa.Column("low_windows", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("last_seen_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("last_explanations", sa.Text(), nullable=True))
        batch.create_index("ix_exam_sessions_session_uuid", ["session_uuid"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("exam_sessions") as batch:
        batch.drop_index("ix_exam_sessions_session_uuid")
        for col in ("last_explanations", "last_seen_at", "low_windows", "last_trust_score",
                    "security_state", "user_agent", "session_uuid"):
            batch.drop_column(col)
