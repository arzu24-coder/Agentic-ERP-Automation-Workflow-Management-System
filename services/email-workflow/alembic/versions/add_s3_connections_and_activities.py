"""Add s3_connections table and register S3 workflow activities.

Revision ID: add_s3_connections_and_activities
Revises: 0010_merge_heads
"""

from __future__ import annotations

import json
from alembic import op
import sqlalchemy as sa

revision: str = "0011_s3_connections"
down_revision: str | None = "0010_merge_heads"
branch_labels = None
depends_on = None

S3_ACTIVITIES = [
    {
        "activity_key": "s3_connection",
        "activity_name": "S3 Connection",
        "category": "STORAGE",
        "description": "Select and validate an existing AWS S3 connection for downstream activities",
        "input_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer", "description": "ID of the stored S3 connection"},
                "AWS_ACCESS_KEY_ID": {"type": "string", "description": "AWS access key ID"},
                "AWS_SECRET_ACCESS_KEY": {"type": "string", "description": "AWS secret access key"},
                "AWS_REGION": {"type": "string", "description": "AWS region (default us-east-1)"},
                "S3_BUCKET_NAME": {"type": "string", "description": "AWS S3 bucket name"}
            },
        },
        "output_schema": {
            "type": "object",       
            "properties": {
                "connection_id": {"type": "integer"},
                "connection_name": {"type": "string"},
                "bucket_name": {"type": "string"},
                "region": {"type": "string"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "AWS_ACCESS_KEY_ID": {"type": "string"},
                "AWS_SECRET_ACCESS_KEY": {"type": "string"},
                "AWS_REGION": {"type": "string"},
                "S3_BUCKET_NAME": {"type": "string"}
            },
        },
    },
    {
        "activity_key": "s3_upload",
        "activity_name": "S3 Upload",
        "category": "STORAGE",
        "description": "Upload a local file or in-memory content to an AWS S3 bucket",
        "input_schema": {
            "type": "object",
            "properties": {
                "object_key": {"type": "string", "description": "Destination key in S3 bucket"},
                "file_path": {"type": "string", "description": "Local path to file to upload"},
                "content": {"type": "string", "description": "Text or byte payload to upload directly"},
                "bucket_name": {"type": "string", "description": "Optional bucket override"},
                "content_type": {"type": "string", "description": "MIME content type"},
            },
            "required": ["object_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "object_key": {"type": "string"},
                "s3_uri": {"type": "string"},
                "size_bytes": {"type": "integer"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "object_key": {"type": "string"},
                "bucket_name": {"type": "string"},
            },
        },
    },
    {
        "activity_key": "s3_download",
        "activity_name": "S3 Download",
        "category": "STORAGE",
        "description": "Download an object from AWS S3 to local storage",
        "input_schema": {
            "type": "object",
            "properties": {
                "object_key": {"type": "string", "description": "Target key in S3 bucket"},
                "dest_path": {"type": "string", "description": "Optional local destination path"},
                "bucket_name": {"type": "string", "description": "Optional bucket override"},
            },
            "required": ["object_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "object_key": {"type": "string"},
                "dest_path": {"type": "string"},
                "size_bytes": {"type": "integer"},
                "content_type": {"type": "string"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "object_key": {"type": "string"},
            },
        },
    },
    {
        "activity_key": "s3_list_objects",
        "activity_name": "S3 List Objects",
        "category": "STORAGE",
        "description": "List objects in an AWS S3 bucket matching a prefix",
        "input_schema": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string", "description": "Prefix filter for object keys"},
                "max_keys": {"type": "integer", "description": "Maximum number of keys to return"},
                "bucket_name": {"type": "string", "description": "Optional bucket override"},
            },
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "prefix": {"type": "string"},
                "objects": {"type": "array"},
                "count": {"type": "integer"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "prefix": {"type": "string"},
                "max_keys": {"type": "integer"},
            },
        },
    },
    {
        "activity_key": "s3_delete_object",
        "activity_name": "S3 Delete Object",
        "category": "STORAGE",
        "description": "Delete an object from an AWS S3 bucket",
        "input_schema": {
            "type": "object",
            "properties": {
                "object_key": {"type": "string", "description": "Object key to delete"},
                "bucket_name": {"type": "string", "description": "Optional bucket override"},
            },
            "required": ["object_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "object_key": {"type": "string"},
                "deleted": {"type": "boolean"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "object_key": {"type": "string"},
            },
        },
    },
    {
        "activity_key": "s3_create_presigned_url",
        "activity_name": "S3 Generate Presigned URL",
        "category": "STORAGE",
        "description": "Generate a temporary presigned URL to download or upload an S3 object",
        "input_schema": {
            "type": "object",
            "properties": {
                "object_key": {"type": "string", "description": "Target object key"},
                "expires_in": {"type": "integer", "description": "URL validity duration in seconds"},
                "client_method": {"type": "string", "description": "Operation type: get_object or put_object"},
                "bucket_name": {"type": "string", "description": "Optional bucket override"},
            },
            "required": ["object_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "object_key": {"type": "string"},
                "presigned_url": {"type": "string"},
                "expires_in": {"type": "integer"},
                "client_method": {"type": "string"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "object_key": {"type": "string"},
                "expires_in": {"type": "integer"},
            },
        },
    },
    {
        "activity_key": "s3_get_object",
        "activity_name": "S3 Get Object Metadata",
        "category": "STORAGE",
        "description": "Fetch metadata and header attributes for an S3 object",
        "input_schema": {
            "type": "object",
            "properties": {
                "object_key": {"type": "string"},
                "bucket_name": {"type": "string"},
            },
            "required": ["object_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "bucket": {"type": "string"},
                "object_key": {"type": "string"},
                "content_length": {"type": "integer"},
                "content_type": {"type": "string"},
                "etag": {"type": "string"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "object_key": {"type": "string"},
            },
        },
    },
    {
        "activity_key": "s3_copy_object",
        "activity_name": "S3 Copy Object",
        "category": "STORAGE",
        "description": "Copy an object within or across AWS S3 buckets",
        "input_schema": {
            "type": "object",
            "properties": {
                "source_key": {"type": "string"},
                "dest_key": {"type": "string"},
                "source_bucket": {"type": "string"},
                "dest_bucket": {"type": "string"},
            },
            "required": ["source_key", "dest_key"],
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "source_bucket": {"type": "string"},
                "source_key": {"type": "string"},
                "dest_bucket": {"type": "string"},
                "dest_key": {"type": "string"},
                "copied": {"type": "boolean"},
            },
        },
        "config_schema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "integer"},
                "source_key": {"type": "string"},
                "dest_key": {"type": "string"},
            },
        },
    },
]


def upgrade() -> None:
    # 1. Create s3_connections table
    op.create_table(
        "s3_connections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_email", sa.String(length=255), nullable=True, server_default="default@tdf.com"),
        sa.Column("connection_name", sa.String(length=255), nullable=True),
        sa.Column("bucket_name", sa.String(length=255), nullable=False),
        sa.Column("region", sa.String(length=50), nullable=False, server_default="us-east-1"),
        sa.Column("access_key_id_encrypted", sa.String(length=1024), nullable=False),
        sa.Column("secret_access_key_encrypted", sa.String(length=1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_s3_connections_id"), "s3_connections", ["id"], unique=False)
    op.create_index(op.f("ix_s3_connections_owner_email"), "s3_connections", ["owner_email"], unique=False)

    # 2. Seed S3 activities into workflow_activities table
    for act in S3_ACTIVITIES:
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
                    :activity_key,
                    :activity_name,
                    :category,
                    :description,
                    '1.0',
                    'temporal',
                    CAST(:input_schema AS jsonb),
                    CAST(:output_schema AS jsonb),
                    CAST(:config_schema AS jsonb),
                    true
                )
                ON CONFLICT (activity_key)
                DO UPDATE SET
                    activity_name = EXCLUDED.activity_name,
                    category = EXCLUDED.category,
                    description = EXCLUDED.description,
                    input_schema = EXCLUDED.input_schema,
                    output_schema = EXCLUDED.output_schema,
                    config_schema = EXCLUDED.config_schema,
                    is_active = EXCLUDED.is_active
                """
            ).bindparams(
                activity_key=act["activity_key"],
                activity_name=act["activity_name"],
                category=act["category"],
                description=act["description"],
                input_schema=json.dumps(act["input_schema"]),
                output_schema=json.dumps(act["output_schema"]),
                config_schema=json.dumps(act["config_schema"]),
            )
        )


def downgrade() -> None:
    for act in S3_ACTIVITIES:
        op.execute(
            sa.text(
                "DELETE FROM workflow_activities WHERE activity_key = :activity_key"
            ).bindparams(activity_key=act["activity_key"])
        )
    op.drop_index(op.f("ix_s3_connections_owner_email"), table_name="s3_connections")
    op.drop_index(op.f("ix_s3_connections_id"), table_name="s3_connections")
    op.drop_table("s3_connections")
