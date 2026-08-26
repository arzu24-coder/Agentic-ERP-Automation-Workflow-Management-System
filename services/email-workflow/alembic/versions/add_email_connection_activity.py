"""Add email_connection workflow activity."""

from alembic import op
import sqlalchemy as sa


revision = "add_email_connection_activity"
down_revision = "21d23d87f7c4"

branch_labels = None
depends_on = None


def upgrade() -> None:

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
                input_schema,
                output_schema,
                config_schema,
                is_active
            )
            VALUES
            (
                'email_connection',
                'Email Connection',
                'COMMUNICATION',
                'Select and validate an existing email connection for downstream email activities',
                '1.0',
                'temporal',
                CAST(
                    '{
                        "type": "object",
                        "properties": {
                            "connection_id": {
                                "type": "integer",
                                "description": "ID of the selected email connection"
                            }
                        },
                        "required": [
                            "connection_id"
                        ]
                    }'
                    AS jsonb
                ),
                CAST(
                    '{
                        "type": "object",
                        "properties": {
                            "connection_id": {
                                "type": "integer"
                            },
                            "connection_name": {
                                "type": ["string", "null"]
                            },
                            "email_address": {
                                "type": "string"
                            },
                            "provider": {
                                "type": ["string", "null"]
                            }
                        }
                    }'
                    AS jsonb
                ),
                CAST(
                    '{
                        "type": "object",
                        "properties": {
                            "connection_id": {
                                "type": "integer"
                            }
                        },
                        "required": [
                            "connection_id"
                        ]
                    }'
                    AS jsonb
                ),
                true
            )
            ON CONFLICT (activity_key)
            DO UPDATE SET
                activity_name = EXCLUDED.activity_name,
                category = EXCLUDED.category,
                description = EXCLUDED.description,
                version = EXCLUDED.version,
                executor_type = EXCLUDED.executor_type,
                input_schema = EXCLUDED.input_schema,
                output_schema = EXCLUDED.output_schema,
                config_schema = EXCLUDED.config_schema,
                is_active = EXCLUDED.is_active
            """
        )
    )


def downgrade() -> None:

    op.execute(
        sa.text(
            """
            DELETE FROM workflow_activities
            WHERE activity_key = 'email_connection'
            """
        )
    )