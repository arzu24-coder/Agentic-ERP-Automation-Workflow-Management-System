"""add outlook email send activity."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '437d7fc20c7c'
down_revision = 'outlook_attach_001'
branch_labels = None
depends_on = None


def upgrade() -> None:

    bind = op.get_bind()

    inspector = sa.inspect(bind)

    if not inspector.has_table(
        "workflow_activities"
    ):
        return

    op.execute(
        sa.text(
            """
            INSERT INTO workflow_activities
            (
                activity_key,
                activity_name,
                category,
                description,
                version,
                executor_type,
                is_active
            )
            VALUES
            (
                'outlook_email_send',
                'Send Outlook Email',
                'COMMUNICATION',
                'Send email using an Outlook mailbox through Microsoft Graph',
                '1.0',
                'temporal',
                true
            )
            ON CONFLICT (activity_key)
            DO UPDATE SET
                activity_name =
                    EXCLUDED.activity_name,
                description =
                    EXCLUDED.description,
                version =
                    EXCLUDED.version,
                executor_type =
                    EXCLUDED.executor_type,
                is_active =
                    EXCLUDED.is_active
            """
        )
    )


def downgrade() -> None:

    bind = op.get_bind()

    inspector = sa.inspect(bind)

    if inspector.has_table(
        "workflow_activities"
    ):
        op.execute(
            sa.text(
                """
                DELETE FROM workflow_activities
                WHERE activity_key =
                    'outlook_email_send'
                """
            )
        )