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

EMAIL_RECEIVE_ACTIVITY = {
    "activity_key": "email_receive",
    "activity_name": "Receive Email",
    "category": "email",
    "description": (
        "Searches an email mailbox for matching emails and "
        "retrieves email details and attachments"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "connection_id": {
                "type": "integer",
                "x-label": "Email Connection",
                "x-widget": "connection",
                "description": (
                    "ID of the email connection used to "
                    "access the mailbox"
                )
            },

            "folder": {
                "type": "string",
                "default": "INBOX",
                "x-label": "Folder",
                "x-widget": "text",
                "description": (
                    "Mailbox folder to search"
                )
            },

            "subject_contains": {
                "type": "string",
                "x-label": "Subject Contains",
                "x-widget": "text",
                "description": (
                    "Return emails whose subject contains "
                    "this text"
                )
            },

            "from": {
                "type": "string",
                "x-label": "From",
                "x-widget": "text",
                "description": (
                    "Optional sender email address"
                )
            },

            "to": {
                "type": "string",
                "x-label": "To",
                "x-widget": "text",
                "description": (
                    "Optional recipient email address"
                )
            },

            "body_contains": {
                "type": "string",
                "x-label": "Body Contains",
                "x-widget": "text",
                "description": (
                    "Optional text that should be present "
                    "in the email body"
                )
            },

            "has_attachment": {
                "type": "boolean",
                "default": False,
                "x-label": "Has Attachment",
                "x-widget": "switch",
                "description": (
                    "Return only emails containing attachments"
                )
            },

            "attachment_name_contains": {
                "type": "string",
                "x-label": "Attachment Name Contains",
                "x-widget": "text",
                "description": (
                    "Optional text to match against "
                    "attachment filenames"
                )
            },

            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 10,
                "x-label": "Maximum Emails",
                "x-widget": "number",
                "description": (
                    "Maximum number of matching emails to return"
                )
            },

            "download_attachments": {
                "type": "boolean",
                "default": False,
                "x-label": "Download Attachments",
                "x-widget": "switch",
                "description": (
                    "Download matching email attachments "
                    "to the configured local/shared storage"
                )
            },

            "download_path": {
                "type": "string",
                "x-label": "Download Path",
                "x-widget": "text",
                "description": (
                    "Directory where attachments should "
                    "be stored when downloading is enabled"
                )
            }
        },

        "required": [
            "connection_id"
        ],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "connection_id": {
                "type": "integer"
            },

            "folder": {
                "type": "string"
            },

            "count": {
                "type": "integer"
            },

            "emails": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "subject": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "from": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "to": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "date": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "body": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "has_attachment": {
                            "type": "boolean"
                        },

                        "attachments": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "filename": {
                                        "type": "string"
                                    },

                                    "content_type": {
                                        "type": [
                                            "string",
                                            "null"
                                        ]
                                    },

                                    "size": {
                                        "type": [
                                            "integer",
                                            "null"
                                        ]
                                    },

                                    "local_path": {
                                        "type": [
                                            "string",
                                            "null"
                                        ]
                                    }
                                }
                            }
                        }
                    }
                }
            },

            "status": {
                "type": "string",
                "enum": [
                    "EMAILS_FOUND",
                    "NO_EMAILS_FOUND"
                ]
            }
        },

        "required": [
            "connection_id",
            "folder",
            "count",
            "emails",
            "status"
        ]
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None
}

HTTP_API_REQUEST_ACTIVITY = {
    "activity_key": "http_api_request",
    "activity_name": "HTTP API Request",
    "category": "integration",
    "description": "Makes HTTP requests to external or internal APIs using configurable methods, headers, query parameters, and request bodies.",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "method": {
                "type": "string",
                "enum": [
                    "GET",
                    "POST",
                    "PUT",
                    "DELETE",
                    "PATCH",
                    "HEAD",
                    "OPTIONS"
                ],
                "x-label": "HTTP Method",
                "x-widget": "select"
            },

            "url": {
                "type": "string",
                "x-label": "Request URL",
                "x-widget": "text"
            },

            "headers": {
                "type": "object",
                "x-label": "Headers",
                "x-widget": "key-value"
            },

            "query_params": {
                "type": "object",
                "x-label": "Query Parameters",
                "x-widget": "key-value"
            },

            "body_type": {
                "type": "string",
                "enum": [
                    "none",
                    "json",
                    "form",
                    "multipart",
                    "text"
                ],
                "x-label": "Body Type",
                "x-widget": "select"
            },

            "body": {
                "type": "object",
                "x-label": "Request Body",
                "x-widget": "json"
            },

            "timeout": {
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "x-label": "Timeout (seconds)",
                "x-widget": "number"
            }
        },

        "required": [
            "method",
            "url"
        ]
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "status_code": {
                "type": "integer",
                "x-label": "Status Code"
            },

            "headers": {
                "type": "object",
                "x-label": "Response Headers"
            },

            "data": {
                "type": "object",
                "x-label": "Response Data"
            },

            "success": {
                "type": "boolean",
                "x-label": "Success"
            }
        },

        "required": [
            "status_code",
            "success"
        ]
    },

    "config_schema": {
        "type": "object",
        "properties": {
            "method": {
                "type": "string",
                "enum": [
                    "GET",
                    "POST",
                    "PUT",
                    "DELETE",
                    "PATCH",
                    "HEAD",
                    "OPTIONS"
                ],
                "x-label": "HTTP Method"
            },

            "url": {
                "type": "string",
                "x-label": "Request URL"
            },

            "headers": {
                "type": "object",
                "x-label": "Headers"
            },

            "query_params": {
                "type": "object",
                "x-label": "Query Parameters"
            },

            "body_type": {
                "type": "string",
                "enum": [
                    "none",
                    "json",
                    "form",
                    "multipart",
                    "text"
                ],
                "x-label": "Body Type"
            },

            "body": {
                "type": "object",
                "x-label": "Request Body"
            },

            "timeout": {
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "x-label": "Timeout (seconds)"
            }
        }
    },

    "is_active": True,
    "created_by": None,
}

S3_CONNECTION_ACTIVITY = {
    "activity_key": "s3_connection",
    "activity_name": "S3 Connection",
    "category": "s3",
    "description": "Creates and validates an AWS S3 connection using AWS credentials and bucket configuration.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "AWS_ACCESS_KEY_ID": {
                "type": "string",
                "x-label": "AWS Access Key ID",
                "x-widget": "text",
            },
            "AWS_SECRET_ACCESS_KEY": {
                "type": "string",
                "x-label": "AWS Secret Access Key",
                "x-widget": "password",
            },
            "AWS_REGION": {
                "type": "string",
                "x-label": "AWS Region",
                "x-widget": "text",
                "default": "ap-south-1",
            },
            "S3_BUCKET_NAME": {
                "type": "string",
                "x-label": "S3 Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_REGION",
            "S3_BUCKET_NAME",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "connection_id": {
                "type": "integer",
                "x-label": "Connection ID",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
            },
            "region": {
                "type": "string",
                "x-label": "AWS Region",
            },
        },
        "required": [
            "connection_id",
            "bucket_name",
            "region",
        ],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 2. S3 Upload
# ---------------------------------------------------------------------------
 
S3_UPLOAD_ACTIVITY = {
    "activity_key": "s3_upload",
    "activity_name": "S3 Upload",
    "category": "s3",
    "description": "Uploads a file or content to an AWS S3 bucket.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
            },
            "file_path": {
                "type": "string",
                "x-label": "File Path",
                "x-widget": "text",
            },
            "content": {
                "type": "string",
                "x-label": "Content",
                "x-widget": "textarea",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
            "content_type": {
                "type": "string",
                "x-label": "Content Type",
                "x-widget": "text",
            },
        },
        "required": [
            "object_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "bucket": {
                "type": "string",
            },
            "object_key": {
                "type": "string",
            },
        },
        "required": [],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 3. S3 Download
# ---------------------------------------------------------------------------
 
S3_DOWNLOAD_ACTIVITY = {
    "activity_key": "s3_download",
    "activity_name": "S3 Download",
    "category": "s3",
    "description": "Downloads an object from an AWS S3 bucket to a local file path.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
            },
            "dest_path": {
                "type": "string",
                "x-label": "Destination Path",
                "x-widget": "text",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [
            "object_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "bucket": {
                "type": "string",
            },
            "object_key": {
                "type": "string",
            },
            "dest_path": {
                "type": "string",
            },
        },
        "required": [],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 4. S3 List Objects
# ---------------------------------------------------------------------------
 
S3_LIST_OBJECTS_ACTIVITY = {
    "activity_key": "s3_list_objects",
    "activity_name": "S3 List Objects",
    "category": "s3",
    "description": "Lists objects available in an AWS S3 bucket.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "prefix": {
                "type": "string",
                "x-label": "Prefix",
                "x-widget": "text",
                "default": "",
            },
            "max_keys": {
                "type": "integer",
                "x-label": "Maximum Keys",
                "x-widget": "number",
                "default": 100,
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "bucket": {
                "type": "string",
            },
            "prefix": {
                "type": "string",
            },
            "objects": {
                "type": "array",
            },
            "count": {
                "type": "integer",
            },
        },
        "required": [
            "objects",
            "count",
        ],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 5. S3 Delete Object
# ---------------------------------------------------------------------------
 
S3_DELETE_OBJECT_ACTIVITY = {
    "activity_key": "s3_delete_object",
    "activity_name": "S3 Delete Object",
    "category": "s3",
    "description": "Deletes an object from an AWS S3 bucket.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [
            "object_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "bucket": {
                "type": "string",
            },
            "object_key": {
                "type": "string",
            },
        },
        "required": [],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 6. S3 Create Presigned URL
# ---------------------------------------------------------------------------
 
S3_PRESIGNED_URL_ACTIVITY = {
    "activity_key": "s3_create_presigned_url",
    "activity_name": "S3 Create Presigned URL",
    "category": "s3",
    "description": "Generates a temporary presigned URL for downloading or uploading an S3 object.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
            },
            "expires_in": {
                "type": "integer",
                "x-label": "Expires In (seconds)",
                "x-widget": "number",
                "default": 3600,
            },
            "client_method": {
                "type": "string",
                "enum": [
                    "get_object",
                    "put_object",
                ],
                "x-label": "Client Method",
                "x-widget": "select",
                "default": "get_object",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [
            "object_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "bucket": {
                "type": "string",
            },
            "object_key": {
                "type": "string",
            },
            "presigned_url": {
                "type": "string",
                "x-label": "Presigned URL",
            },
            "expires_in": {
                "type": "integer",
            },
            "client_method": {
                "type": "string",
            },
        },
        "required": [
            "presigned_url",
        ],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 7. S3 Get Object Metadata
# ---------------------------------------------------------------------------
 
S3_GET_OBJECT_ACTIVITY = {
    "activity_key": "s3_get_object",
    "activity_name": "S3 Get Object Metadata",
    "category": "s3",
    "description": "Retrieves metadata and attributes of an object stored in an AWS S3 bucket.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
            },
        },
        "required": [
            "object_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "content_length": {
                "type": "integer",
                "x-label": "Content Length",
            },
            "content_type": {
                "type": "string",
                "x-label": "Content Type",
            },
            "etag": {
                "type": "string",
                "x-label": "ETag",
            },
            "last_modified": {
                "type": "string",
                "x-label": "Last Modified",
            },
            "metadata": {
                "type": "object",
                "x-label": "Metadata",
            },
        },
        "required": [],
    },
 
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}
 
 
# ---------------------------------------------------------------------------
# 8. S3 Copy Object
# ---------------------------------------------------------------------------
 
S3_COPY_OBJECT_ACTIVITY = {
    "activity_key": "s3_copy_object",
    "activity_name": "S3 Copy Object",
    "category": "s3",
    "description": "Copies an object from one S3 location to another S3 location.",
    "version": "1.0",
    "executor_type": "temporal",
 
    "input_schema": {
        "type": "object",
        "properties": {
            "source_key": {
                "type": "string",
                "x-label": "Source Object Key",
                "x-widget": "text",
            },
            "dest_key": {
                "type": "string",
                "x-label": "Destination Object Key",
                "x-widget": "text",
            },
            "source_bucket": {
                "type": "string",
                "x-label": "Source Bucket",
                "x-widget": "text",
            },
            "dest_bucket": {
                "type": "string",
                "x-label": "Destination Bucket",
                "x-widget": "text",
            },
        },
        "required": [
            "source_key",
            "dest_key",
        ],
    },
 
    "output_schema": {
        "type": "object",
        "properties": {
            "source_bucket": {
                "type": "string",
            },
            "source_key": {
                "type": "string",
            },
            "dest_bucket": {
                "type": "string",
            },
            "dest_key": {
                "type": "string",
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


BROWSER_FIND_ELEMENT_ACTIVITY = {
    "activity_key": "browser_find_element",
    "activity_name": "Find Element",
    "category": "browser",
    "description": (
        "Finds an element in the current browser page "
        "using CSS, XPath, text, label, placeholder, "
        "role, test-id, or attribute selectors."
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

            "target": {
                "type": "object",
                "x-label": "Element Target",
                "x-widget": "selector",
                "description": (
                    "Defines how the element should be located."
                ),
                "properties": {
                    "strategy": {
                        "type": "string",
                        "enum": [
                            "css",
                            "xpath",
                            "text",
                            "label",
                            "placeholder",
                            "role",
                            "test_id",
                            "attribute",
                        ],
                        "default": "css",
                        "x-label": "Selector Strategy",
                        "x-widget": "select",
                    },

                    "value": {
                        "type": "string",
                        "x-label": "Selector Value",
                        "x-widget": "text",
                    },

                    "role": {
                        "type": "string",
                        "x-label": "ARIA Role",
                        "x-widget": "text",
                    },

                    "name": {
                        "type": "string",
                        "x-label": "Accessible Name / Attribute Name",
                        "x-widget": "text",
                    },
                },
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },

            "strict": {
                "type": "boolean",
                "default": False,
                "x-label": "Strict Mode",
                "x-widget": "switch",
                "description": (
                    "Requires exactly one matching element."
                ),
            },

            "require_visible": {
                "type": "boolean",
                "default": False,
                "x-label": "Require Visible",
                "x-widget": "switch",
                "description": (
                    "Fails if the matched element is not visible."
                ),
            },
        },

        "required": [
            "session_id",
            "target",
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "session_id": {
                "type": "string",
            },

            "target": {
                "type": "object",
            },

            "matched_count": {
                "type": "integer",
            },

            "element": {
                "type": "object",
                "properties": {
                    "tag": {
                        "type": "string",
                    },
                    "id": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "name": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "type": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "role": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "aria_label": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "placeholder": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "text": {
                        "type": "string",
                    },
                    "value": {
                        "type": [
                            "string",
                            "null",
                        ],
                    },
                    "attributes": {
                        "type": "object",
                    },
                },
            },

            "visible": {
                "type": "boolean",
            },

            "enabled": {
                "type": "boolean",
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
                    "FOUND",
                ],
            },
        },

        "required": [
            "session_id",
            "target",
            "matched_count",
            "element",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


BROWSER_DOUBLE_CLICK_ACTIVITY = {
    "activity_key": "browser_double_click",
    "activity_name": "Double Click Element",
    "category": "browser",
    "description": (
        "Double-clicks an element in an existing "
        "browser session using a Playwright selector"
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
                    "to double click, for example "
                    "#file-row or "
                    ".file-item."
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

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "description": (
                    "Optional double-click-specific "
                    "timeout. If omitted, the browser "
                    "session default timeout is used."
                ),
            },

            "force": {
                "type": "boolean",
                "default": False,
                "x-label": "Force Double Click",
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
                "enum": [
                    "DOUBLE_CLICKED",
                ],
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

BROWSER_CLEAR_TEXT_ACTIVITY = {
    "activity_key": "browser_clear_text",
    "activity_name": "Clear Text",
    "category": "browser",
    "description": (
        "Clears text or the current value from an "
        "element in an existing browser session"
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
                    "Playwright selector for the input, "
                    "textarea, or editable element to clear. "
                    "For example #username or #password."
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
                    "CLEARED",
                ],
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

BROWSER_GET_TEXT_ACTIVITY = {
    "activity_key": "browser_get_text",
    "activity_name": "Get Text",
    "category": "browser",
    "description": (
        "Gets the visible text from an element "
        "in an existing browser session"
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
                    "whose visible text should be retrieved. "
                    "For example #flash or .message."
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
                    "TEXT_RETRIEVED",
                ],
            },

            "text": {
                "type": "string",
            },

            "text_length": {
                "type": "integer",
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
            "text",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}





ACTIVITIES = [EMAIL_CONNECTION_ACTIVITY, EMAIL_SEND_ACTIVITY, EMAIL_RECEIVE_ACTIVITY, HTTP_API_REQUEST_ACTIVITY, S3_CONNECTION_ACTIVITY,
    S3_UPLOAD_ACTIVITY,
    S3_DOWNLOAD_ACTIVITY,
    S3_LIST_OBJECTS_ACTIVITY,
    S3_DELETE_OBJECT_ACTIVITY,
    S3_PRESIGNED_URL_ACTIVITY,
    S3_GET_OBJECT_ACTIVITY,
    S3_COPY_OBJECT_ACTIVITY, 
    BROWSER_OPEN_ACTIVITY, BROWSER_NAVIGATE_ACTIVITY, BROWSER_CLICK_ACTIVITY, 
    BROWSER_TYPE_ACTIVITY, BROWSER_FIND_ELEMENT_ACTIVITY, BROWSER_DOUBLE_CLICK_ACTIVITY,
    BROWSER_CLEAR_TEXT_ACTIVITY, BROWSER_GET_TEXT_ACTIVITY, ]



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
