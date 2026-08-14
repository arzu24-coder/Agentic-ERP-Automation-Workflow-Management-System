"""repair missing execution tables

Revision ID: repair_execution_tables
Revises: 01e2a0aa721c
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "repair_execution_tables"
down_revision = "01e2a0aa721c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_executions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("execution_key", sa.String(length=100), nullable=False),
        sa.Column("workflow_id", sa.Integer(), nullable=False),
        sa.Column("workflow_version", sa.Integer(), nullable=True),
        sa.Column("temporal_workflow_id", sa.String(length=255), nullable=True),
        sa.Column("temporal_run_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="PENDING"),
        sa.Column("input_data", JSONB(), nullable=True),
        sa.Column("output_data", JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workflow_id"], ["workflows.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_key"),
    )

    op.create_index(
        "ix_workflow_executions_id",
        "workflow_executions",
        ["id"],
    )

    op.create_index(
        "ix_workflow_executions_execution_key",
        "workflow_executions",
        ["execution_key"],
        unique=True,
    )

    op.create_index(
        "ix_workflow_executions_workflow_id",
        "workflow_executions",
        ["workflow_id"],
    )

    op.create_table(
        "activity_executions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("execution_id", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.String(length=100), nullable=False),
        sa.Column("activity_key", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="PENDING"),
        sa.Column("input_data", JSONB(), nullable=True),
        sa.Column("output_data", JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["execution_id"], ["workflow_executions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_activity_executions_id",
        "activity_executions",
        ["id"],
    )

    op.create_index(
        "ix_activity_executions_execution_id",
        "activity_executions",
        ["execution_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_activity_executions_execution_id",
        table_name="activity_executions",
    )
    op.drop_index(
        "ix_activity_executions_id",
        table_name="activity_executions",
    )
    op.drop_table("activity_executions")

    op.drop_index(
        "ix_workflow_executions_workflow_id",
        table_name="workflow_executions",
    )
    op.drop_index(
        "ix_workflow_executions_execution_key",
        table_name="workflow_executions",
    )
    op.drop_index(
        "ix_workflow_executions_id",
        table_name="workflow_executions",
    )
    op.drop_table("workflow_executions")