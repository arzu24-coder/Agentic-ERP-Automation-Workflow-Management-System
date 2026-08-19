"""create Outlook email attachment metadata table."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "outlook_attach_001"

down_revision = (
    "0008_identity_only",
    "b70ce02630db",
)

branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    inspector = sa.inspect(bind)

    if not inspector.has_table(
        "outlook_email_attachments"
    ):
        op.create_table(
            "outlook_email_attachments",

            sa.Column(
                "id",
                sa.Integer(),
                primary_key=True,
                nullable=False,
            ),

            sa.Column(
                "message_id",
                sa.String(512),
                nullable=False,
            ),

            sa.Column(
                "attachment_id",
                sa.String(512),
                nullable=False,
            ),

            sa.Column(
                "folder",
                sa.String(255),
                nullable=False,
            ),

            sa.Column(
                "sender",
                sa.String(320),
                nullable=True,
            ),

            sa.Column(
                "recipient",
                sa.String(320),
                nullable=True,
            ),

            sa.Column(
                "subject",
                sa.String(1000),
                nullable=True,
            ),

            sa.Column(
                "received_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),

            sa.Column(
                "attachment_name",
                sa.String(1000),
                nullable=False,
            ),

            sa.Column(
                "attachment_content_type",
                sa.String(255),
                nullable=True,
            ),

            sa.Column(
                "attachment_size",
                sa.Integer(),
                nullable=True,
            ),

            sa.Column(
                "local_file_path",
                sa.Text(),
                nullable=True,
            ),

            sa.Column(
                "download_status",
                sa.String(20),
                nullable=False,
                server_default="PENDING",
            ),

            sa.Column(
                "downloaded_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),

            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),

            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),

            sa.UniqueConstraint(
                "message_id",
                "attachment_id",
                name="uq_outlook_message_attachment",
            ),
        )

    # Indexes are created separately so the migration
    # remains safe when the table already exists.

    existing_indexes = {
        index["name"]
        for index in inspector.get_indexes(
            "outlook_email_attachments"
        )
    }

    if (
        "ix_outlook_attachment_status"
        not in existing_indexes
    ):
        op.create_index(
            "ix_outlook_attachment_status",
            "outlook_email_attachments",
            ["download_status"],
        )

    if (
        "ix_outlook_attachment_received_at"
        not in existing_indexes
    ):
        op.create_index(
            "ix_outlook_attachment_received_at",
            "outlook_email_attachments",
            ["received_at"],
        )

    # Register the activity in the workflow catalog.

    workflow_activities_exists = inspector.has_table(
        "workflow_activities"
    )

    if workflow_activities_exists:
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
                    'outlook_email_receive',
                    'Receive Outlook Email',
                    'COMMUNICATION',
                    'Receive Outlook email and download invoice/document attachments through Microsoft Graph',
                    '1.0',
                    'temporal',
                    true
                )
                ON CONFLICT (activity_key) DO UPDATE SET
                    activity_name = EXCLUDED.activity_name,
                    description = EXCLUDED.description,
                    version = EXCLUDED.version,
                    executor_type = EXCLUDED.executor_type,
                    is_active = EXCLUDED.is_active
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
                WHERE activity_key = 'outlook_email_receive'
                """
            )
        )

    if inspector.has_table(
        "outlook_email_attachments"
    ):
        existing_indexes = {
            index["name"]
            for index in inspector.get_indexes(
                "outlook_email_attachments"
            )
        }

        if (
            "ix_outlook_attachment_received_at"
            in existing_indexes
        ):
            op.drop_index(
                "ix_outlook_attachment_received_at",
                table_name="outlook_email_attachments",
            )

        if (
            "ix_outlook_attachment_status"
            in existing_indexes
        ):
            op.drop_index(
                "ix_outlook_attachment_status",
                table_name="outlook_email_attachments",
            )

        op.drop_table(
            "outlook_email_attachments"
        )