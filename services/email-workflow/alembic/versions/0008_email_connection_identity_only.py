"""remove SMTP and IMAP credentials from email connections.

Revision ID: 0008_identity_only
Revises: 0007_email_receive
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0008_identity_only"
down_revision: str | None = "0007_email_receive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


IDENTITY_ONLY_COLUMNS = (
    "smtp_host",
    "smtp_port",
    "smtp_username",
    "smtp_password",
    "smtp_use_tls",
    "imap_host",
    "imap_port",
    "imap_username",
    "imap_password",
    "imap_use_tls",
)


def upgrade() -> None:
    """Remove legacy SMTP/IMAP credentials if they still exist."""

    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_columns = {
        column["name"]
        for column in inspector.get_columns("email_connections")
    }

    for column in IDENTITY_ONLY_COLUMNS:
        if column in existing_columns:
            op.drop_column("email_connections", column)


def downgrade() -> None:
    """Credential columns are intentionally not recreated."""

    pass