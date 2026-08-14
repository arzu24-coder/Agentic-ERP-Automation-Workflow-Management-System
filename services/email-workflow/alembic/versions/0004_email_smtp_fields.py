"""add smtp fields to email_connections

Revision ID: 0004_email_smtp_fields
Revises: 0003_generic_workflows
Create Date: 2026-08-11 00:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0004_email_smtp_fields"
down_revision: Union[str, None] = "0003_generic_workflows"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_connections", sa.Column("smtp_host", sa.String(length=255), nullable=True))
    op.add_column("email_connections", sa.Column("smtp_port", sa.Integer(), nullable=True))
    op.add_column("email_connections", sa.Column("smtp_username", sa.String(length=255), nullable=True))
    op.add_column("email_connections", sa.Column("smtp_password", sa.String(length=255), nullable=True))
    op.add_column("email_connections", sa.Column("smtp_use_tls", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("email_connections", "smtp_use_tls")
    op.drop_column("email_connections", "smtp_password")
    op.drop_column("email_connections", "smtp_username")
    op.drop_column("email_connections", "smtp_port")
    op.drop_column("email_connections", "smtp_host")
