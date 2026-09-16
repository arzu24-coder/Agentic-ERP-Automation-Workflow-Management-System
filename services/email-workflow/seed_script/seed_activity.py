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


BROWSER_OPEN_ACTIVITY = {
    "activity_key": "browser_open",
    "activity_name": "Open Browser",
    "category": "browser",
    "description": (
        "Opens a Playwright browser session "
        "for downstream browser automation activities"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "browser": {
                "type": "string",
                "enum": [
                    "chromium",
                    "firefox",
                    "webkit",
                ],
                "default": "chromium",
                "x-label": "Browser",
                "x-widget": "select",
            },

            "headless": {
                "type": "boolean",
                "default": True,
                "x-label": "Headless",
                "x-widget": "checkbox",
            },

            "viewport_width": {
                "type": "integer",
                "default": 1280,
                "minimum": 320,
                "maximum": 7680,
                "x-label": "Viewport Width",
            },

            "viewport_height": {
                "type": "integer",
                "default": 720,
                "minimum": 240,
                "maximum": 4320,
                "x-label": "Viewport Height",
            },

            "timeout": {
                "type": "integer",
                "default": 30000,
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
            },
        },
        "required": [],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "x-label": "Browser Session ID",
            },
            "browser": {
                "type": "string",
            },
            "headless": {
                "type": "boolean",
            },
            "viewport": {
                "type": "object",
                "properties": {
                    "width": {
                        "type": "integer"
                    },
                    "height": {
                        "type": "integer"
                    },
                },
            },
            "timeout": {
                "type": "integer",
            },
            "url": {
                "type": "string",
            },
            "title": {
                "type": "string",
            },
            "status": {
                "type": "string",
                "enum": ["OPEN"],
            },
        },
        "required": [
            "session_id",
            "browser",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_NAVIGATE_ACTIVITY = {
    "activity_key": "browser_navigate",
    "activity_name": "Navigate URL",
    "category": "browser",
    "description": (
        "Navigates an existing browser "
        "session to a URL"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "x-label": (
                    "Browser Session ID"
                ),
                "x-widget": "text",
                "description": (
                    "Session ID returned by "
                    "browser_open. Supports workflow "
                    "references such as "
                    "{{open_browser_1.data.session_id}}."
                ),
            },

            "url": {
                "type": "string",
                "x-label": "URL",
                "x-widget": "url",
            },

            "wait_until": {
                "type": "string",
                "enum": [
                    "commit",
                    "domcontentloaded",
                    "load",
                    "networkidle",
                ],
                "default": "load",
                "x-label": "Wait Until",
                "x-widget": "select",
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "description": (
                    "Optional navigation-specific "
                    "timeout. If omitted, the browser "
                    "session default timeout is used."
                ),
            },
        },

        "required": [
            "session_id",
            "url",
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
            },
            "url": {
                "type": "string",
            },
            "title": {
                "type": "string",
            },
            "status": {
                "type": "string",
                "enum": [
                    "NAVIGATED"
                ],
            },
            "http_status": {
                "type": [
                    "integer",
                    "null",
                ],
            },
            "wait_until": {
                "type": "string",
            },
        },

        "required": [
            "session_id",
            "url",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_CLICK_ACTIVITY = {
    "activity_key": "browser_click",
    "activity_name": "Click Element",
    "category": "browser",
    "description": (
        "Clicks an element in an existing browser "
        "session using a Playwright selector"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {

            "session_id": {
                "type": "string",
                "x-label": "Browser Session ID",
                "x-widget": "text",
                "description": (
                    "Session ID returned by browser_open. "
                    "Supports references such as "
                    "{{open_browser_1.data.session_id}}."
                ),
            },

            "selector": {
                "type": "string",
                "x-label": "Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector for the element "
                    "to click, for example #username or "
                    "button[type='submit']."
                ),
            },

            "button": {
                "type": "string",
                "enum": [
                    "left",
                    "middle",
                    "right",
                ],
                "default": "left",
                "x-label": "Mouse Button",
                "x-widget": "select",
            },

            "click_count": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10,
                "default": 1,
                "x-label": "Click Count",
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "description": (
                    "Optional click-specific timeout. "
                    "If omitted, the browser session "
                    "default timeout is used."
                ),
            },

            "force": {
                "type": "boolean",
                "default": False,
                "x-label": "Force Click",
                "x-widget": "switch",
                "description": (
                    "Skip normal actionability checks. "
                    "Use only when necessary."
                ),
            },
        },

        "required": [
            "session_id",
            "selector",
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "session_id": {
                "type": "string",
            },
            "selector": {
                "type": "string",
            },
            "status": {
                "type": "string",
                "enum": ["CLICKED"],
            },
            "url": {
                "type": "string",
            },
            "title": {
                "type": "string",
            },
            "button": {
                "type": "string",
            },
            "click_count": {
                "type": "integer",
            },
            "force": {
                "type": "boolean",
            },
        },

        "required": [
            "session_id",
            "selector",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_TYPE_ACTIVITY = {
    "activity_key": "browser_type",
    "activity_name": "Type Text",
    "category": "browser",
    "description": (
        "Types text into an element in an existing "
        "browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {

            "session_id": {
                "type": "string",
                "x-label": "Browser Session ID",
                "x-widget": "text",
                "description": (
                    "Session ID returned by browser_open. "
                    "Supports references such as "
                    "{{open_browser_1.data.session_id}}."
                ),
            },

            "selector": {
                "type": "string",
                "x-label": "Selector",
                "x-widget": "text",
                "description": (
                    "Selector of the input element. "
                    "For example #username or "
                    "#password."
                ),
            },

            "text": {
                "type": "string",
                "x-label": "Text",
                "x-widget": "text",
                "description": (
                    "Text to enter into the selected "
                    "element."
                ),
            },

            "clear_before_type": {
                "type": "boolean",
                "default": True,
                "x-label": "Clear Before Type",
                "x-widget": "switch",
                "description": (
                    "Clears the existing value before "
                    "entering the text."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "description": (
                    "Optional activity-specific timeout. "
                    "If omitted, the browser session "
                    "default timeout is used."
                ),
            },
        },

        "required": [
            "session_id",
            "selector",
            "text",
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {

            "session_id": {
                "type": "string",
            },

            "selector": {
                "type": "string",
            },

            "status": {
                "type": "string",
                "enum": [
                    "TYPED",
                ],
            },

            "text_length": {
                "type": "integer",
            },

            "clear_before_type": {
                "type": "boolean",
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },
        },

        "required": [
            "session_id",
            "selector",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

ACTIVITIES = [EMAIL_CONNECTION_ACTIVITY, EMAIL_SEND_ACTIVITY, BROWSER_OPEN_ACTIVITY, 
              BROWSER_NAVIGATE_ACTIVITY, BROWSER_CLICK_ACTIVITY, BROWSER_TYPE_ACTIVITY]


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
