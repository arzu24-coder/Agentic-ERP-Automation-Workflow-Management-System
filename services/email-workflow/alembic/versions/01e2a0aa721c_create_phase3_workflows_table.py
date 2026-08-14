"""create phase3 workflows table

Revision ID: 01e2a0aa721c
Revises: 90031aed6862
Create Date: 2026-08-12 09:30:44.190651
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "01e2a0aa721c"
down_revision: Union[str, None] = "90031aed6862"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "phase3_workflows",

        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True,
            autoincrement=True,
            nullable=False,
        ),

        sa.Column(
            "workflow_name",
            sa.String(length=255),
            nullable=False,
        ),

        sa.Column(
            "description",
            sa.Text(),
            nullable=True,
        ),

        sa.Column(
            "workflow_json",
            postgresql.JSONB(),
            nullable=False,
        ),

        sa.Column(
            "status",
            sa.String(length=50),
            nullable=False,
            server_default="DRAFT",
        ),

        sa.Column(
            "version",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),

        sa.Column(
            "created_by",
            sa.String(length=255),
            nullable=True,
        ),

        sa.Column(
            "updated_by",
            sa.String(length=255),
            nullable=True,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),

        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),

        sa.UniqueConstraint(
            "workflow_name",
            name="uq_phase3_workflows_workflow_name",
        ),
    )

    op.create_index(
        "ix_phase3_workflows_id",
        "phase3_workflows",
        ["id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_phase3_workflows_id",
        table_name="phase3_workflows",
    )

    op.drop_table("phase3_workflows")