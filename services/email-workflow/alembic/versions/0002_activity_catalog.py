"""create activity catalog table

Revision ID: 0002_activity_catalog
Revises: 0001_initial_email_connections
Create Date: 2026-08-11 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = "0002_activity_catalog"
down_revision: Union[str, None] = "0001_initial_email_connections"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "activities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("activity_key", sa.String(length=100), nullable=False),
        sa.Column("activity_name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("version", sa.String(length=50), nullable=False, server_default="1.0.0"),
        sa.Column("executor_type", sa.String(length=50), nullable=False, server_default="internal"),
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
    op.create_index(op.f("ix_activities_id"), "activities", ["id"], unique=False)
    op.create_index(op.f("ix_activities_activity_key"), "activities", ["activity_key"], unique=True)

    activities_table = sa.table(
        "activities",
        sa.column("activity_key", sa.String),
        sa.column("activity_name", sa.String),
        sa.column("category", sa.String),
        sa.column("description", sa.Text),
        sa.column("executor_type", sa.String),
        sa.column("is_active", sa.Boolean),
    )
    op.bulk_insert(
        activities_table,
        [
            {
                "activity_key": "invoice_extraction",
                "activity_name": "Invoice Extraction",
                "category": "AI_DOCUMENT",
                "description": "Extracts structured invoice data via the existing Invoice Model Service.",
                "executor_type": "internal",
                "is_active": True,
            },
            {
                "activity_key": "email_send",
                "activity_name": "Send Email",
                "category": "COMMUNICATION",
                "description": "Sends an email, resolving template variables from prior activity outputs.",
                "executor_type": "internal",
                "is_active": True,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_activities_activity_key"), table_name="activities")
    op.drop_index(op.f("ix_activities_id"), table_name="activities")
    op.drop_table("activities")
