"""014_erp_connections

Create the unified ``erp_connections`` table for ERPNext, Odoo, SAP, Zoho,
and Custom REST API connections.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-10 11:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "erp_connections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("connection_name", sa.String(length=255), nullable=False),
        sa.Column("erp_type", sa.String(length=50), nullable=False),
        sa.Column("base_url", sa.String(length=1024), nullable=False),
        sa.Column("auth_type", sa.String(length=50), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("created_by", "connection_name", name="uq_erp_connections_owner_name"),
    )
    op.create_index(op.f("ix_erp_connections_id"), "erp_connections", ["id"], unique=False)
    op.create_index(op.f("ix_erp_connections_connection_name"), "erp_connections", ["connection_name"], unique=False)
    op.create_index(op.f("ix_erp_connections_erp_type"), "erp_connections", ["erp_type"], unique=False)
    op.create_index(op.f("ix_erp_connections_status"), "erp_connections", ["status"], unique=False)
    op.create_index(op.f("ix_erp_connections_created_by"), "erp_connections", ["created_by"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_erp_connections_created_by"), table_name="erp_connections")
    op.drop_index(op.f("ix_erp_connections_status"), table_name="erp_connections")
    op.drop_index(op.f("ix_erp_connections_erp_type"), table_name="erp_connections")
    op.drop_index(op.f("ix_erp_connections_connection_name"), table_name="erp_connections")
    op.drop_index(op.f("ix_erp_connections_id"), table_name="erp_connections")
    op.drop_table("erp_connections")
