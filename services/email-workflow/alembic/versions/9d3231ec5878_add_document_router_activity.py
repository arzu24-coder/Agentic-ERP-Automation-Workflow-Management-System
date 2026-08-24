"""add document router activity"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9d3231ec5878'
down_revision = '437d7fc20c7c'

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
                'document_router',
                'Document Router',
                'DOCUMENT_PROCESSING',
                'Classify an incoming document and return its detected document type',
                '1.0',
                'temporal',
                CAST(
                    '{
                        "type": "object",
                        "properties": {
                            "file_name": {
                                "type": "string"
                            },
                            "file_url": {
                                "type": "string"
                            },
                            "content_type": {
                                "type": "string"
                            }
                        },
                        "required": [
                            "file_name"
                        ]
                    }'
                    AS jsonb
                ),
                CAST(
                    '{
                        "type": "object",
                        "properties": {
                            "document_type": {
                                "type": "string"
                            },
                            "confidence": {
                                "type": "number"
                            },
                            "matched_rule": {
                                "type": ["string", "null"]
                            },
                            "file_name": {
                                "type": "string"
                            },
                            "file_url": {
                                "type": ["string", "null"]
                            },
                            "content_type": {
                                "type": ["string", "null"]
                            }
                        }
                    }'
                    AS jsonb
                ),
                CAST(
                    '{
                        "type": "object",
                        "properties": {}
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
            WHERE activity_key = 'document_router'
            """
        )
    )