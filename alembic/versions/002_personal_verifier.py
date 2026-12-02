"""002_personal_verifier

Stores per-user biometric templates:
* behavior_profiles.baseline_vectors - 7D window vectors for the free-text verifier
* enrollment_buffers.feature_vector  - full 7D vector of each enrollment window
* phrase_templates                   - per-user template for the enrollment phrase
* audit_logs                         - the hash-chained audit table, which was defined
                                       in the models but missing from 001, so every
                                       audit write failed on a migrated database

Revision ID: 002_personal_verifier
Revises: 001_initial_schema
Create Date: 2026-12-02 15:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "002_personal_verifier"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if "audit_logs" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
            sa.Column("actor", sa.String(), nullable=False),
            sa.Column("action", sa.String(), nullable=False),
            sa.Column("target", sa.String(), nullable=False),
            sa.Column("result", sa.String(), nullable=False),
            sa.Column("details", sa.String(), nullable=True),
            sa.Column("ip_address", sa.String(), nullable=True),
            sa.Column("previous_hash", sa.String(length=64), nullable=False),
            sa.Column("event_hash", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_audit_logs_id"), "audit_logs", ["id"], unique=False)

    with op.batch_alter_table("behavior_profiles") as batch:
        batch.add_column(sa.Column("baseline_vectors", sa.Text(), nullable=True))
    with op.batch_alter_table("enrollment_buffers") as batch:
        batch.add_column(sa.Column("feature_vector", sa.Text(), nullable=True))

    op.create_table(
        "phrase_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("phrase", sa.String(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("n_samples", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id"),
    )
    op.create_index(op.f("ix_phrase_templates_id"), "phrase_templates", ["id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_logs_id"), table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index(op.f("ix_phrase_templates_id"), table_name="phrase_templates")
    op.drop_table("phrase_templates")
    with op.batch_alter_table("enrollment_buffers") as batch:
        batch.drop_column("feature_vector")
    with op.batch_alter_table("behavior_profiles") as batch:
        batch.drop_column("baseline_vectors")
