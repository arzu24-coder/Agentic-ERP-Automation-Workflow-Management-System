"""remove SMTP and IMAP credentials from email connections

Revision ID: 0008_identity_only
Revises: 0007_email_receive
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_identity_only"
down_revision: str | None = "0007_email_receive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in (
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
    ):
        op.drop_column("email_connections", column)


def downgrade() -> None:
    # Credential columns are intentionally not recreated during downgrade.
    pass
