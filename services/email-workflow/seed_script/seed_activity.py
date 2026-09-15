"""Seed the `workflow_activities` catalog with email_connection and email_send.

Run from inside the container:

    docker exec docforensic-email-workflow python seed_script/seed_activity.py
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.activity import WorkflowActivity

EMAIL_CONNECTION_ACTIVITY = {
    "activity_key": "email_connection",
    "activity_name": "Email Connection",
    "category": "email",
    "description": "Verifies and stores mailbox credentials (IMAP+SMTP) for downstream email activities",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "connection_name": {
                "type": "string",
                "x-label": "Connection Name",
            },
            "email_address": {
                "type": "string",
                "x-label": "Email Address",
                "x-widget": "email",

            },
            "provider": {
                "type": "string",
                "enum": ["gmail", "outlook", "office365"],
                "x-label": "Provider",
                "x-widget": "select",
            },
            "app_password": {
                "type": "string",
                "x-label": "App Password",
                "x-widget": "password",
            },
            "owner_email": {
                "type": "string",
                "x-label": "Owner Email (optional)",
                "x-widget": "email",
            },
        },
        "required": ["connection_name", "email_address", "provider", "app_password"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "connection_id": {
                "type": "integer",
                "x-label": "Connection ID",
            },
            "owner_email": {
                "type": "string",
                "x-label": "Owner Email",
            },
            "connection_name": {
                "type": "string",
                "x-label": "Connection Name",
            },
            "email_address": {
                "type": "string",
                "x-label": "Email Address",
            },
            "provider": {
                "type": "string",
                "x-label": "Provider",
            },
            "reused": {
                "type": "boolean",
                "x-label": "Reused Existing",
            },
        },
        "required": ["connection_id", "provider"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

EMAIL_SEND_ACTIVITY = {
    "activity_key": "email_send",
    "activity_name": "Send Email",
    "category": "email",
    "description": "Sends an email using a connection established by an upstream email_connection node",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "x-label": "To",
            },
            "subject": {
                "type": "string",
                "x-label": "Subject",
            },
            "body": {
                "type": "string",
                "x-label": "Body",
            },
        },
        "required": ["to", "subject"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "message_id": {
                "type": "string",
                "x-label": "Message ID",
            },
        },
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

ACTIVITIES = [EMAIL_CONNECTION_ACTIVITY, EMAIL_SEND_ACTIVITY]


async def seed() -> None:
    async with SessionLocal() as db:
        for data in ACTIVITIES:
            existing = await db.scalar(
                select(WorkflowActivity).where(
                    WorkflowActivity.activity_key == data["activity_key"]
                )
            )

            if existing is not None:
                for field, value in data.items():
                    setattr(existing, field, value)
                print(f"Updated: {data['activity_key']}")
            else:
                db.add(WorkflowActivity(**data))
                print(f"Created: {data['activity_key']}")

        await db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
