"""add inbound email connection fields and receive activity

Revision ID: 0007_email_receive
Revises: 90031aed6862
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_email_receive"
down_revision: Union[str, None] = "90031aed6862"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_connections", sa.Column("imap_host", sa.String(255), nullable=True))
    op.add_column("email_connections", sa.Column("imap_port", sa.Integer(), nullable=True))
    op.add_column("email_connections", sa.Column("imap_username", sa.String(255), nullable=True))
    op.add_column("email_connections", sa.Column("imap_password", sa.String(255), nullable=True))
    op.add_column("email_connections", sa.Column("imap_use_tls", sa.Boolean(), nullable=True))
    op.execute(
        sa.text(
            "INSERT INTO workflow_activities "
            "(activity_key, activity_name, category, description, version, executor_type, is_active) "
            "VALUES (:key, :name, :category, :description, :version, :executor, :active) "
            "ON CONFLICT (activity_key) DO NOTHING"
        ).bindparams(
            key="email_receive",
            name="Receive Email",
            category="COMMUNICATION",
            description="Read matching messages and attachments from an email mailbox",
            version="1.0",
            executor="temporal",
            active=True,
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM workflow_activities WHERE activity_key = 'email_receive'"))
    op.drop_column("email_connections", "imap_use_tls")
    op.drop_column("email_connections", "imap_password")
    op.drop_column("email_connections", "imap_username")
    op.drop_column("email_connections", "imap_port")
    op.drop_column("email_connections", "imap_host")