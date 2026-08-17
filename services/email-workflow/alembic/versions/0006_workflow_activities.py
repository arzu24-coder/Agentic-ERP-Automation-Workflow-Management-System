"""create isolated workflow_activities table

Revision ID: 0006_workflow_activities
Revises:
Create Date: 2026-08-12 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, insert


# revision identifiers, used by Alembic.
revision: str = "0006_workflow_activities"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = ("phase3_activity_catalog",)
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("workflow_activities"):
        op.create_table(
            "workflow_activities",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("activity_key", sa.String(length=100), nullable=False),
            sa.Column("activity_name", sa.String(length=255), nullable=False),
            sa.Column("category", sa.String(length=100), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("version", sa.String(length=50), nullable=False, server_default="1.0"),
            sa.Column("executor_type", sa.String(length=50), nullable=False, server_default="temporal"),
            sa.Column("input_schema", JSONB(), nullable=True),
            sa.Column("output_schema", JSONB(), nullable=True),
            sa.Column("config_schema", JSONB(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.String(length=255), nullable=True),
            sa.Column("updated_by", sa.String(length=255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("activity_key"),
        )

    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_workflow_activities_id "
            "ON workflow_activities (id)"
        )
    )
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_workflow_activities_activity_key "
            "ON workflow_activities (activity_key)"
        )
    )

    workflow_activities = sa.table(
        "workflow_activities",
        sa.column("activity_key", sa.String),
        sa.column("activity_name", sa.String),
        sa.column("category", sa.String),
        sa.column("description", sa.Text),
        sa.column("version", sa.String),
        sa.column("executor_type", sa.String),
        sa.column("is_active", sa.Boolean),
    )

    rows = [
        {
            "activity_key": "invoice_extraction",
            "activity_name": "Invoice Extraction",
            "category": "AI_DOCUMENT",
            "description": "Extract structured information from an invoice",
            "version": "1.0",
            "executor_type": "temporal",
            "is_active": True,
        },
        {
            "activity_key": "email_send",
            "activity_name": "Send Email",
            "category": "COMMUNICATION",
            "description": "Send an email using an email connection",
            "version": "1.0",
            "executor_type": "temporal",
            "is_active": True,
        },
        {
            "activity_key": "email_receive",
            "activity_name": "Receive Email",
            "category": "COMMUNICATION",
            "description": "Read matching messages and attachments from an email mailbox",
            "version": "1.0",
            "executor_type": "temporal",
            "is_active": True,
        },
    ]

    stmt = insert(workflow_activities).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["activity_key"])
    op.execute(stmt)


def downgrade() -> None:
    op.drop_index(op.f("ix_workflow_activities_activity_key"), table_name="workflow_activities")
    op.drop_index(op.f("ix_workflow_activities_id"), table_name="workflow_activities")
    op.drop_table("workflow_activities")
