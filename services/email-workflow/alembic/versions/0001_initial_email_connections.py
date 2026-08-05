"""initial email_connections table

Revision ID: 0001_initial_email_connections
Revises:
Create Date: 2026-02-20 09:59:35.569412
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0001_initial_email_connections"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_connections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_email", sa.String(length=255), nullable=False),
        sa.Column("connection_name", sa.String(length=255), nullable=True),
        sa.Column("email_address", sa.String(length=255), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_email_connections_id"), "email_connections", ["id"], unique=False)
    op.create_index(op.f("ix_email_connections_owner_email"), "email_connections", ["owner_email"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_email_connections_owner_email"), table_name="email_connections")
    op.drop_index(op.f("ix_email_connections_id"), table_name="email_connections")
    op.drop_table("email_connections")
