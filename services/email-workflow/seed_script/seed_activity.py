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
                "x-widget": "text",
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
                "x-widget": "email",
            },
            "cc": {
            "type": "string",
            "x-label": "CC",
            "x-widget": "email",
            },
            "bcc": {
                "type": "string",
                "x-label": "BCC",
                "x-widget": "email",
            },
            "subject": {
                "type": "string",
                "x-label": "Subject",
                "x-widget": "text",
            },
            "body": {
                "type": "string",
                "x-label": "Body",
                "x-widget": "textarea",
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
            "to": {
            "type": "string",
            "x-label": "To",
            },
            "cc": {
                "type": "string",
                "x-label": "CC",
            },
            "bcc": {
                "type": "string",
                "x-label": "BCC",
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
                "x-widget": "select",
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
                "x-widget": "checkbox",
                "description": (
                    "Return only emails containing attachments"
                )
            },

            "attachment_file_type": {
                "type": "string",
                "default": "any",
                "x-label": "Attachment File Type",
                "x-widget": "text",
                "description": (
                    "Only keep attachments with this extension "
                    "(e.g. \"pdf\"). Comma-separate for multiple "
                    "(e.g. \"pdf,docx,png\"). Leave blank or \"any\" "
                    "for no filtering"
                )
            },

            "attachment_name_contains": {
                "type": "string",
                "x-label": "Attachment Name Contains",
                "x-widget": "text",
                "description": (
                    "Optional text to match against attachment "
                    "filenames. Comma-separate for multiple values "
                    "(matches if the filename contains any of them, "
                    "e.g. \"invoice,receipt\")"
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
                "x-widget": "checkbox",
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

        "required": [],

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

                        "cc": {
                            "type": [
                                "string",
                                "null"
                            ]
                        },

                        "bcc": {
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

EMAIL_REPLY_ACTIVITY = {
    "activity_key": "email_reply",
    "activity_name": "Reply to Email",
    "category": "email",
    "description": (
        "Replies to every email found by the connected Email "
        "Receive activity, deriving recipients, subject, "
        "folder, and threading from each original message"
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
                    "send the reply"
                )
            },

            "reply_all": {
                "type": "boolean",
                "default": False,
                "x-label": "Reply All",
                "x-widget": "checkbox",
                "description": (
                    "Reply to all original recipients, not "
                    "just the sender"
                )
            },

            "include_attachments": {
                "type": "boolean",
                "default": False,
                "x-label": "Include Attachments",
                "x-widget": "checkbox",
                "description": (
                    "Re-attach the original message's attachments "
                    "to the reply. If the upstream Email Receive "
                    "node filtered attachments (e.g. PDF only), "
                    "only those filtered attachments are re-attached"
                )
            },

            "body": {
                "type": "string",
                "x-label": "Reply Body",
                "x-widget": "textarea",
                "description": (
                    "Body text to send as the reply, applied "
                    "to every message in the batch"
                )
            }
        },

        "required": [
            "body"
        ],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "replies": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": ["string", "null"]
                        },

                        "success": {
                            "type": "boolean"
                        },

                        "data": {
                            "type": ["object", "null"]
                        },

                        "error": {
                            "type": ["string", "null"]
                        }
                    }
                }
            },

            "count": {
                "type": "integer"
            },

            "success_count": {
                "type": "integer"
            }
        },

        "required": [
            "replies",
            "count",
            "success_count"
        ]
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None
}

EMAIL_FORWARD_ACTIVITY = {
    "activity_key": "email_forward",
    "activity_name": "Forward Email",
    "category": "email",
    "description": (
        "Forwards every email found by the connected Email "
        "Receive activity to new recipients"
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
                    "send the forward"
                )
            },

            "to": {
                "type": "string",
                "x-label": "Forward To",
                "x-widget": "text",
                "description": (
                    "Recipient(s) to forward the email to"
                )
            },

            "comment": {
                "type": "string",
                "x-label": "Comment",
                "x-widget": "textarea",
                "description": (
                    "Optional note prepended above the "
                    "quoted forwarded message"
                )
            },

            "include_attachments": {
                "type": "boolean",
                "default": True,
                "x-label": "Include Attachments",
                "x-widget": "checkbox",
                "description": (
                    "Carry over the original message's "
                    "attachments"
                )
            }
        },

        "required": [
            "to"
        ],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "forwards": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": ["string", "null"]
                        },

                        "success": {
                            "type": "boolean"
                        },

                        "data": {
                            "type": ["object", "null"]
                        },

                        "error": {
                            "type": ["string", "null"]
                        }
                    }
                }
            },

            "count": {
                "type": "integer"
            },

            "success_count": {
                "type": "integer"
            }
        },

        "required": [
            "forwards",
            "count",
            "success_count"
        ]
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None
}

EMAIL_MOVE_ACTIVITY = {
    "activity_key": "email_move",
    "activity_name": "Move Email",
    "category": "email",
    "description": (
        "Moves every email found by the connected Email "
        "Receive activity into a different folder"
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
                    "move the message"
                )
            },

            "dest_folder": {
                "type": "string",
                "x-label": "Destination Folder",
                "x-widget": "text",
                "description": (
                    "Folder to move matching messages into "
                    "(e.g. Archive, Trash, a custom label)"
                )
            }
        },

        "required": [
            "dest_folder"
        ],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "moves": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": ["string", "null"]
                        },

                        "success": {
                            "type": "boolean"
                        },

                        "data": {
                            "type": ["object", "null"]
                        },

                        "error": {
                            "type": ["string", "null"]
                        }
                    }
                }
            },

            "count": {
                "type": "integer"
            },

            "success_count": {
                "type": "integer"
            }
        },

        "required": [
            "moves",
            "count",
            "success_count"
        ]
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None
}

EMAIL_DELETE_ACTIVITY = {
    "activity_key": "email_delete",
    "activity_name": "Delete Email",
    "category": "email",
    "description": (
        "Deletes every email found by the connected Email "
        "Receive activity — moves to Trash by default, or "
        "permanently deletes when Hard Delete is enabled"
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
                    "delete the message"
                )
            },

            "hard": {
                "type": "boolean",
                "default": False,
                "x-label": "Hard Delete",
                "x-widget": "checkbox",
                "description": (
                    "Permanently expunge the message instead "
                    "of moving it to Trash. This cannot be "
                    "undone."
                )
            }
        },

        "required": [],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "deletions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": ["string", "null"]
                        },

                        "success": {
                            "type": "boolean"
                        },

                        "data": {
                            "type": ["object", "null"]
                        },

                        "error": {
                            "type": ["string", "null"]
                        }
                    }
                }
            },

            "count": {
                "type": "integer"
            },

            "success_count": {
                "type": "integer"
            }
        },

        "required": [
            "deletions",
            "count",
            "success_count"
        ]
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None
}

EMAIL_MARK_READ_ACTIVITY = {
    "activity_key": "email_mark_read",
    "activity_name": "Mark Read/Unread",
    "category": "email",
    "description": (
        "Marks every email found by the connected Email "
        "Receive activity as read or unread"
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
                    "update the message"
                )
            },

            "read": {
                "type": "boolean",
                "default": True,
                "x-label": "Mark As Read",
                "x-widget": "checkbox",
                "description": (
                    "True marks matching messages as read; "
                    "False marks them as unread"
                )
            }
        },

        "required": [],

        "additionalProperties": False
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "updates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "message_id": {
                            "type": ["string", "null"]
                        },

                        "success": {
                            "type": "boolean"
                        },

                        "data": {
                            "type": ["object", "null"]
                        },

                        "error": {
                            "type": ["string", "null"]
                        }
                    }
                }
            },

            "count": {
                "type": "integer"
            },

            "success_count": {
                "type": "integer"
            }
        },

        "required": [
            "updates",
            "count",
            "success_count"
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
                "x-widget": "url"
            },

            "auth_type": {
                "type": "string",
                "enum": [
                    "NONE",
                    "BASIC",
                    "BEARER"
                ],
                "default": "NONE",
                "options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "basic", "value": "BASIC"},
                    {"label": "bearer", "value": "BEARER"}
                ],
                "x-options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "basic", "value": "BASIC"},
                    {"label": "bearer", "value": "BEARER"}
                ],
                "x-enum-labels": {
                    "NONE": "none",
                    "BASIC": "basic",
                    "BEARER": "bearer"
                },
                "x-label": "Authentication Type",
                "x-widget": "select"
            },

            "username": {
                "type": "string",
                "x-label": "Username",
                "x-widget": "text",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BASIC"},
                "show_if": {"auth_type": "BASIC"},
                "x-condition": {"auth_type": "BASIC"},
                "x-display-if": {"auth_type": "BASIC"},
                "description": "Username for Basic Authentication."
            },

            "password": {
                "type": "string",
                "x-label": "Password",
                "x-widget": "password",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BASIC"},
                "show_if": {"auth_type": "BASIC"},
                "x-condition": {"auth_type": "BASIC"},
                "x-display-if": {"auth_type": "BASIC"},
                "description": "Password for Basic Authentication."
            },

            "token": {
                "type": "string",
                "x-label": "Bearer Token",
                "x-widget": "password",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BEARER"},
                "show_if": {"auth_type": "BEARER"},
                "x-condition": {"auth_type": "BEARER"},
                "x-display-if": {"auth_type": "BEARER"},
                "description": "Token for Bearer Token Authentication."
            },

            "headers": {
                "type": "object",
                "x-label": "Headers",
                "x-widget": "textarea"
            },

            "query_params": {
                "type": "object",
                "x-label": "Query Parameters",
                "x-widget": "key-value"
            },

            "body_type": {
                "type": "string",
                "enum": [
                    "NONE",
                    "FORM_DATA",
                    "FORM_URLENCODED",
                    "RAW"
                ],
                "default": "NONE",
                "options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "form-data", "value": "FORM_DATA"},
                    {"label": "x-www-form-urlencoded", "value": "FORM_URLENCODED"},
                    {"label": "raw", "value": "RAW"}
                ],
                "x-options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "form-data", "value": "FORM_DATA"},
                    {"label": "x-www-form-urlencoded", "value": "FORM_URLENCODED"},
                    {"label": "raw", "value": "RAW"}
                ],
                "x-enum-labels": {
                    "NONE": "none",
                    "FORM_DATA": "form-data",
                    "FORM_URLENCODED": "x-www-form-urlencoded",
                    "RAW": "raw"
                },
                "x-label": "Body Type",
                "x-widget": "select"
            },

            "body": {
                "type": "object",
                "x-label": "Request Body",
                "x-widget": "textarea"
            },

            "files": {
                "type": "array",
                "items": {
                    "type": "string"
                },
                "x-label": "File / Multimedia",
                "x-widget": "multifile",
                "description": "Select one or multiple images, PDFs, documents, or multimedia files for multipart upload."
            },

            "file_field_name": {
                "type": "string",
                "x-label": "File Field Name",
                "x-widget": "text",
                "default": "file",
                "description": "Multipart form field name expected by the target API, for example file, image, avatar, or document."
            },

            "timeout": {
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "x-label": "Timeout (seconds)",
                "x-widget": "number"
            }
        },

        "dependencies": {
            "auth_type": {
                "oneOf": [
                    {
                        "properties": {
                            "auth_type": {"enum": ["NONE"]}
                        }
                    },
                    {
                        "properties": {
                            "auth_type": {"enum": ["BASIC"]},
                            "username": {"type": "string"},
                            "password": {"type": "string"}
                        }
                    },
                    {
                        "properties": {
                            "auth_type": {"enum": ["BEARER"]},
                            "token": {"type": "string"}
                        }
                    }
                ]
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
                "x-label": "HTTP Method",
                "x-widget": "select"
            },

            "url": {
                "type": "string",
                "x-label": "Request URL",
                "x-widget": "url"
            },

            "auth_type": {
                "type": "string",
                "enum": [
                    "NONE",
                    "BASIC",
                    "BEARER"
                ],
                "default": "NONE",
                "options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "basic", "value": "BASIC"},
                    {"label": "bearer", "value": "BEARER"}
                ],
                "x-options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "basic", "value": "BASIC"},
                    {"label": "bearer", "value": "BEARER"}
                ],
                "x-enum-labels": {
                    "NONE": "none",
                    "BASIC": "basic",
                    "BEARER": "bearer"
                },
                "x-label": "Authentication Type",
                "x-widget": "select"
            },

            "username": {
                "type": "string",
                "x-label": "Username",
                "x-widget": "text",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BASIC"},
                "show_if": {"auth_type": "BASIC"},
                "x-condition": {"auth_type": "BASIC"},
                "x-display-if": {"auth_type": "BASIC"},
                "description": "Username for Basic Authentication."
            },

            "password": {
                "type": "string",
                "x-label": "Password",
                "x-widget": "password",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BASIC"},
                "show_if": {"auth_type": "BASIC"},
                "x-condition": {"auth_type": "BASIC"},
                "x-display-if": {"auth_type": "BASIC"},
                "description": "Password for Basic Authentication."
            },

            "token": {
                "type": "string",
                "x-label": "Bearer Token",
                "x-widget": "password",
                "x-depends-on": "auth_type",
                "depends_on": "auth_type",
                "x-show-if": {"auth_type": "BEARER"},
                "show_if": {"auth_type": "BEARER"},
                "x-condition": {"auth_type": "BEARER"},
                "x-display-if": {"auth_type": "BEARER"},
                "description": "Token for Bearer Token Authentication."
            },

            "headers": {
                "type": "object",
                "x-label": "Headers",
                "x-widget": "textarea"
            },

            "query_params": {
                "type": "object",
                "x-label": "Query Parameters",
                "x-widget": "key-value"
            },

            "body_type": {
                "type": "string",
                "enum": [
                    "NONE",
                    "FORM_DATA",
                    "FORM_URLENCODED",
                    "RAW"
                ],
                "default": "NONE",
                "options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "form-data", "value": "FORM_DATA"},
                    {"label": "x-www-form-urlencoded", "value": "FORM_URLENCODED"},
                    {"label": "raw", "value": "RAW"}
                ],
                "x-options": [
                    {"label": "none", "value": "NONE"},
                    {"label": "form-data", "value": "FORM_DATA"},
                    {"label": "x-www-form-urlencoded", "value": "FORM_URLENCODED"},
                    {"label": "raw", "value": "RAW"}
                ],
                "x-enum-labels": {
                    "NONE": "none",
                    "FORM_DATA": "form-data",
                    "FORM_URLENCODED": "x-www-form-urlencoded",
                    "RAW": "raw"
                },
                "x-label": "Body Type",
                "x-widget": "select"
            },

            "body": {
                "type": "object",
                "x-label": "Request Body",
                "x-widget": "textarea"
            },

            "files": {
                "type": "array",
                "items": {
                    "type": "string"
                },
                "x-label": "File / Multimedia",
                "x-widget": "multifile",
                "description": "Select one or multiple images, PDFs, documents, or multimedia files for multipart upload."
            },

            "file_field_name": {
                "type": "string",
                "x-label": "File Field Name",
                "x-widget": "text",
                "default": "file",
                "description": "Multipart form field name expected by the target API, for example file, image, avatar, or document."
            },

            "timeout": {
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "x-label": "Timeout (seconds)",
                "x-widget": "number"
            }
        },

        "dependencies": {
            "auth_type": {
                "oneOf": [
                    {
                        "properties": {
                            "auth_type": {"enum": ["NONE"]}
                        }
                    },
                    {
                        "properties": {
                            "auth_type": {"enum": ["BASIC"]},
                            "username": {"type": "string"},
                            "password": {"type": "string"}
                        }
                    },
                    {
                        "properties": {
                            "auth_type": {"enum": ["BEARER"]},
                            "token": {"type": "string"}
                        }
                    }
                ]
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
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "description": "AWS S3 bucket name",
            },
            "region": {
                "type": "string",
                "x-label": "AWS Region",
                "description": "AWS region where the S3 bucket is located",
            },
            "access_key_id": {
                "type": "string",
                "x-label": "Access Key ID",
                "description": "AWS access key ID",
            },
            "secret_access_key": {
                "type": "string",
                "x-label": "Secret Access Key",
                "x-widget": "password",
                "description": "AWS secret access key",
            },
        },
        "required": [
            "bucket_name",
            "region",
            "access_key_id",
            "secret_access_key",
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
    "description": "Uploads a file to an AWS S3 bucket.",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "x-label": "File Path",
                "x-widget": "file",
                "description": "Path to the local file to upload (optional if connected to upstream activity)",
            },
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
                "description": "Destination key in S3 (optional, defaults to filename)",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
            },
            "content_type": {
                "type": "string",
                "x-label": "Content Type",
                "x-widget": "text",
                "description": "MIME type (optional, e.g. application/pdf, image/png)",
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
            "object_key": {
                "type": "string",
            },
            "s3_uri": {
                "type": "string",
            },
            "size_bytes": {
                "type": "integer",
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
                "description": "S3 object key to download",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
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
                "description": "Filter objects by key prefix (optional)",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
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
                "description": "S3 object key to delete",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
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
            "deleted": {
                "type": "boolean",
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
    "activity_name": "S3 Presigned URL",
    "category": "s3",
    "description": "Generates a temporary presigned URL for downloading an S3 object.",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "object_key": {
                "type": "string",
                "x-label": "Object Key",
                "x-widget": "text",
                "description": "S3 object key",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
            },
            "expires_in": {
                "type": "integer",
                "x-label": "Expires In (seconds)",
                "x-widget": "number",
                "default": 3600,
                "description": "URL expiration time in seconds (default: 3600)",
            },
            "response_content_type": {
                "type": "string",
                "x-label": "Response Content Type",
                "x-widget": "text",
                "description": "Content-Type header override (e.g. application/pdf)",
            },
            "response_content_disposition": {
                "type": "string",
                "x-label": "Response Content Disposition",
                "x-widget": "text",
                "description": "Content-Disposition header override (e.g. inline or attachment)",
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
# 7. S3 Get Object
# ---------------------------------------------------------------------------

S3_GET_OBJECT_ACTIVITY = {
    "activity_key": "s3_get_object",
    "activity_name": "S3 Get Object",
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
                "description": "S3 object key",
            },
            "bucket_name": {
                "type": "string",
                "x-label": "Bucket Name",
                "x-widget": "text",
                "description": "AWS S3 bucket name (optional, overrides connection bucket)",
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
            "source_object_key": {
                "type": "string",
                "x-label": "Source Object Key",
                "x-widget": "text",
                "description": "Source object key to copy from",
            },
            "destination_object_key": {
                "type": "string",
                "x-label": "Destination Object Key",
                "x-widget": "text",
                "description": "Destination object key to copy to",
            },
            "source_bucket_name": {
                "type": "string",
                "x-label": "Source Bucket Name",
                "x-widget": "text",
                "description": "Source bucket name (optional, overrides connection bucket)",
            },
            "destination_bucket_name": {
                "type": "string",
                "x-label": "Destination Bucket Name",
                "x-widget": "text",
                "description": "Destination bucket name (optional, overrides connection bucket)",
            },
        },
        "required": [
            "source_object_key",
            "destination_object_key",
        ],
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "source_bucket_name": {
                "type": "string",
            },
            "source_object_key": {
                "type": "string",
            },
            "destination_bucket_name": {
                "type": "string",
            },
            "destination_object_key": {
                "type": "string",
            },
            "copied": {
                "type": "boolean",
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
                "x-widget": "number",
            },

            "viewport_height": {
                "type": "integer",
                "default": 720,
                "minimum": 240,
                "maximum": 4320,
                "x-label": "Viewport Height",
                "x-widget": "number",
            },

            "timeout": {
                "type": "integer",
                "default": 30000,
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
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
    "activity_name": "Browser Navigate URL",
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
                "x-widget": "number",
                "description": (
                    "Optional navigation-specific "
                    "timeout. If omitted, the browser "
                    "session default timeout is used."
                ),
            },
        },

        "required": [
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
    "activity_name": "Browser Click Element",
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
                "x-widget": "number",
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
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
                "x-widget": "checkbox",
                "description": (
                    "Skip normal actionability checks. "
                    "Use only when necessary."
                ),
            },
        },

        "required": [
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
    "activity_name": "Browser Type Text",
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
                "x-widget": "checkbox",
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
                "x-widget": "number",
                "description": (
                    "Optional activity-specific timeout. "
                    "If omitted, the browser session "
                    "default timeout is used."
                ),
            },
        },

        "required": [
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

# ---------------------------------------------------------------------------
# PDF Activities
# ---------------------------------------------------------------------------

MERGE_PDF_ACTIVITY = {
    "activity_key": "merge_pdf",
    "activity_name": "Merge PDF",
    "category": "pdf",
    "description": "Merge multiple PDF files into one PDF while preserving order.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "x-label": "Input Files",
                "x-widget": "multifile",
            },
            "output_filename": {
                "type": "string",
                "x-label": "Output Filename",
                "x-widget": "text",
            },
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "total_pages": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

SPLIT_PDF_ACTIVITY = {
    "activity_key": "split_pdf",
    "activity_name": "Split PDF",
    "category": "pdf",
    "description": "Split one PDF into multiple single-page or selected-page PDFs.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "pages": {"type": "array", "items": {"type": "integer"}, "x-label": "Pages (optional)", "x-widget": "text"},
            "output_prefix": {"type": "string", "x-label": "Output Prefix", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "files": {"type": "array", "items": {"type": "string"}},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}



DELETE_PAGES_ACTIVITY = {
    "activity_key": "delete_pages",
    "activity_name": "Delete Pages",
    "category": "pdf",
    "description": "Delete specified pages from a PDF and return modified file.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "pages": {"type": "array", "items": {"type": "integer"}, "x-label": "Pages to Delete", "x-widget": "text"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["pages"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "remaining_pages": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

ADD_PAGES_ACTIVITY = {
    "activity_key": "add_pages",
    "activity_name": "Add Pages",
    "category": "pdf",
    "description": "Add or append pages from another PDF into an existing PDF.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Target PDF", "x-widget": "file"},
            "source_file": {"type": "string", "x-label": "Source PDF", "x-widget": "file"},
            "source_pages": {"type": "array", "items": {"type": "integer"}, "x-label": "Source Pages", "x-widget": "text"},
            "position": {"type": "string", "x-label": "Position ('beginning', 'end', or page number)", "x-widget": "text"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["source_file"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "total_pages": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

COMPRESS_PDF_ACTIVITY = {
    "activity_key": "compress_pdf",
    "activity_name": "Compress PDF",
    "category": "pdf",
    "description": "Compress PDF file by compressing content streams, downsampling images, and reducing file size.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "compression": {
                "type": "string",
                "enum": ["low", "medium", "high"],
                "default": "medium",
                "x-options": [
                    {"label": "Low", "value": "low"},
                    {"label": "Medium", "value": "medium"},
                    {"label": "High", "value": "high"},
                ],
                "x-enum-labels": {
                    "low": "Low",
                    "medium": "Medium",
                    "high": "High",
                },
                "x-label": "Compression Level",
                "x-widget": "select",
            },
            "dpi": {
                "type": "integer",
                "default": 150,
                "minimum": 30,
                "maximum": 600,
                "x-label": "Image Resolution (DPI)",
                "x-widget": "number",
            },
            "quality": {
                "type": "integer",
                "default": 70,
                "minimum": 1,
                "maximum": 100,
                "x-label": "Image Quality (%)",
                "x-widget": "number",
            },
            "color_mode": {
                "type": "string",
                "enum": ["original", "grayscale", "monochrome"],
                "default": "original",
                "x-options": [
                    {"label": "Original", "value": "original"},
                    {"label": "Grayscale", "value": "grayscale"},
                    {"label": "Monochrome", "value": "monochrome"},
                ],
                "x-enum-labels": {
                    "original": "Original",
                    "grayscale": "Grayscale",
                    "monochrome": "Monochrome",
                },
                "x-label": "Color Mode",
                "x-widget": "select",
            },
            "output_filename": {
                "type": "string",
                "default": "compressed.pdf",
                "x-label": "Output Filename",
                "x-widget": "text",
            },
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "filename": {"type": "string"},
            "compression_level": {"type": "string"},
            "dpi": {"type": "integer"},
            "quality": {"type": "integer"},
            "color_mode": {"type": "string"},
            "original_size": {"type": "integer"},
            "compressed_size": {"type": "integer"},
            "bytes_saved": {"type": "integer"},
            "compression_percentage": {"type": "number"},
            "reduced": {"type": "boolean"},
            "note": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

PROTECT_PDF_ACTIVITY = {
    "activity_key": "protect_pdf",
    "activity_name": "Protect PDF",
    "category": "pdf",
    "description": "Encrypt a PDF file with password protection.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "password": {"type": "string", "x-label": "Password", "x-widget": "password"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["password"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

UNLOCK_PDF_ACTIVITY = {
    "activity_key": "unlock_pdf",
    "activity_name": "Unlock PDF",
    "category": "pdf",
    "description": "Remove password protection from an encrypted PDF.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "password": {"type": "string", "x-label": "Password", "x-widget": "password"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["password"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

CONVERT_PDF_ACTIVITY = {
    "activity_key": "convert_pdf",
    "activity_name": "Convert PDF",
    "category": "pdf",
    "description": "Convert a PDF into other document formats (docx, xlsx, image, txt).",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "target_format": {"type": "string", "enum": ["docx", "xlsx", "image", "txt"], "x-label": "Target Format", "x-widget": "select"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["target_format"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "target_format": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

PDF_TO_WORD_ACTIVITY = {
    "activity_key": "pdf_to_word",
    "activity_name": "PDF to Word",
    "category": "pdf",
    "description": "Convert PDF document content into a Microsoft Word (.docx) document.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "pages_converted": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

PDF_TO_EXCEL_ACTIVITY = {
    "activity_key": "pdf_to_excel",
    "activity_name": "PDF to Excel",
    "category": "pdf",
    "description": "Extract tabular and structured data from a PDF into an Excel (.xlsx) file.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "sheets_created": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

PDF_TO_IMAGE_ACTIVITY = {
    "activity_key": "pdf_to_image",
    "activity_name": "PDF to Image",
    "category": "pdf",
    "description": "Render PDF pages into image files (PNG or JPEG).",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "format": {"type": "string", "enum": ["png", "jpg"], "x-label": "Format", "x-widget": "select"},
            "dpi": {"type": "integer", "x-label": "DPI (resolution)", "x-widget": "number"},
            "pages": {"type": "string", "x-label": "Pages ('all' or array of numbers)", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "files": {"type": "array", "items": {"type": "string"}},
            "count": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

WORD_TO_PDF_ACTIVITY = {
    "activity_key": "word_to_pdf",
    "activity_name": "Word to PDF",
    "category": "pdf",
    "description": "Convert Microsoft Word (.docx) document into a standard PDF.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input Word Document (.docx)", "x-widget": "file"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

SEARCH_PDF_ACTIVITY = {
    "activity_key": "search_pdf",
    "activity_name": "Search PDF",
    "category": "pdf",
    "description": "Search text within a PDF and return matching pages and contextual snippets.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "query": {"type": "string", "x-label": "Search Query", "x-widget": "search"},
            "case_sensitive": {"type": "boolean", "x-label": "Case Sensitive", "x-widget": "checkbox"},
        },
        "required": ["query"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "found": {"type": "boolean"},
            "total_matches": {"type": "integer"},
            "matches": {"type": "array", "items": {"type": "object"}},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

GET_PDF_METADATA_ACTIVITY = {
    "activity_key": "get_pdf_metadata",
    "activity_name": "Get PDF Metadata",
    "category": "pdf",
    "description": "Retrieve document metadata properties from a PDF file.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "metadata": {"type": "object"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DIGITAL_SIGNATURE_ACTIVITY = {
    "activity_key": "digital_signature",
    "activity_name": "Digital Signature",
    "category": "pdf",
    "description": "Cryptographically sign a PDF document using an RSA or ECDSA private key.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "private_key": {"type": "string", "x-label": "Private Key (PEM or path)", "x-widget": "password"},
            "passphrase": {"type": "string", "x-label": "Passphrase (optional)", "x-widget": "password"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": ["private_key"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "signature_file": {"type": "string"},
            "signature": {"type": "string"},
            "algorithm": {"type": "string"},
            "document_hash": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

WATERMARK_PDF_ACTIVITY = {
    "activity_key": "watermark_pdf",
    "activity_name": "Watermark PDF",
    "category": "pdf",
    "description": "Apply a text watermark across PDF pages with customizable opacity and rotation.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "text": {"type": "string", "x-label": "Watermark Text", "x-widget": "text"},
            "opacity": {"type": "number", "x-label": "Opacity (0.1 - 1.0)", "x-widget": "number"},
            "rotation": {"type": "number", "x-label": "Rotation (degrees)", "x-widget": "number"},
            "font_size": {"type": "integer", "x-label": "Font Size", "x-widget": "number"},
            "pages": {"type": "string", "x-label": "Pages ('all' or array)", "x-widget": "text"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

STAMP_PDF_ACTIVITY = {
    "activity_key": "stamp_pdf",
    "activity_name": "Stamp PDF",
    "category": "pdf",
    "description": "Apply an approval or status stamp with border to a PDF page.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "x-label": "Input PDF", "x-widget": "file"},
            "text": {"type": "string", "x-label": "Stamp Text (e.g. APPROVED)", "x-widget": "text"},
            "page": {"type": "integer", "x-label": "Page Number (1-indexed)", "x-widget": "number"},
            "position": {"type": "string", "enum": ["top-right", "top-left", "bottom-right", "bottom-left", "center"], "x-label": "Position", "x-widget": "select"},
            "color": {"type": "string", "enum": ["red", "blue", "green", "black"], "x-label": "Color", "x-widget": "select"},
            "date": {"type": "string", "x-label": "Date Stamp", "x-widget": "date"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
            "stamped_page": {"type": "integer"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

CREATE_PDF_ACTIVITY = {
    "activity_key": "create_pdf",
    "activity_name": "Create PDF",
    "category": "pdf",
    "description": "Generate a new PDF document from structured text content.",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "x-label": "Document Title", "x-widget": "text"},
            "content": {"type": "string", "x-label": "Body Content", "x-widget": "textarea"},
            "page_size": {"type": "string", "enum": ["A4", "LETTER"], "x-label": "Page Size", "x-widget": "select"},
            "author": {"type": "string", "x-label": "Author", "x-widget": "text"},
            "output_filename": {"type": "string", "x-label": "Output Filename", "x-widget": "text"},
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "file": {"type": "string"},
        },
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_FIND_ELEMENT_ACTIVITY = {
    "activity_key": "browser_find_element",
    "activity_name": "Browser Find Element",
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
                "x-widget": "checkbox",
                "description": (
                    "Requires exactly one matching element."
                ),
            },

            "require_visible": {
                "type": "boolean",
                "default": False,
                "x-label": "Require Visible",
                "x-widget": "checkbox",
                "description": (
                    "Fails if the matched element is not visible."
                ),
            },
        },

        "required": [
            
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
    "activity_name": "Browser Double Click Element",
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
                "x-widget": "number",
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
                "x-widget": "checkbox",
                "description": (
                    "Skip normal actionability checks. "
                    "Use only when necessary."
                ),
            },
        },

        "required": [
            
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
    "activity_name": "Browser Clear Text",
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
                "x-widget": "number",
                "description": (
                    "Optional activity-specific timeout. "
                    "If omitted, the browser session "
                    "default timeout is used."
                ),
            },
        },

        "required": [
            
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
    "activity_name": "Browser Get Text",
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
                "x-widget": "number",
                "description": (
                    "Optional activity-specific timeout. "
                    "If omitted, the browser session "
                    "default timeout is used."
                ),
            },
        },

        "required": [
            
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


BROWSER_UPLOAD_FILE_ACTIVITY = {
    "activity_key": "browser_upload_file",
    "activity_name": "Browser Upload File",
    "category": "browser",
    "description": (
        "Uploads a local file to a file input "
        "element in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            

            "selector": {
                "type": "string",
                "x-label": "File Input Selector",
                "x-widget": "text",
                "description": (
                    "Selector for the HTML file input. "
                    "Example: input[type='file']"
                ),
            },

            "file_path": {
                "type": "string",
                "x-label": "File Path",
                "x-widget": "file",
                "description": (
                    "Absolute path of the file available "
                    "inside the Temporal worker."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
            
            "selector",
            "file_path",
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

            "file_path": {
                "type": "string",
            },

            "file_name": {
                "type": "string",
            },

            "file_size": {
                "type": "integer",
            },

            "status": {
                "type": "string",
                "enum": [
                    "UPLOADED",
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
            "file_path",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


BROWSER_DOWNLOAD_FILE_ACTIVITY = {
    "activity_key": "browser_download_file",
    "activity_name": "Browser Download File",
    "category": "browser",
    "description": (
        "Triggers a browser download and saves "
        "the downloaded file internally"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Download Element Selector",
                "x-widget": "text",
                "description": (
                    "Selector of the element that "
                    "triggers the download."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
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

            "file_path": {
                "type": "string",
            },

            "file_name": {
                "type": "string",
            },

            "file_size": {
                "type": "integer",
            },

            "suggested_filename": {
                "type": "string",
            },

            "status": {
                "type": "string",
                "enum": [
                    "DOWNLOADED",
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
            "file_path",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


BROWSER_SCREENSHOT_ACTIVITY = {
    "activity_key": "browser_screenshot",
    "activity_name": "Browser Take Screenshot",
    "category": "browser",
    "description": (
        "Captures a screenshot of the current browser page "
        "or a specific element"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            "screenshot_type": {
                "type": "string",
                "enum": [
                    "page",
                    "element",
                ],
                "default": "page",
                "x-label": "Screenshot Type",
                "x-widget": "select",
            },

            "selector": {
                "type": "string",
                "x-label": "Element Selector",
                "x-widget": "text",
                "description": (
                    "Required when screenshot_type is "
                    "element."
                ),
            },

            "full_page": {
                "type": "boolean",
                "default": False,
                "x-label": "Full Page",
                "x-widget": "checkbox",
                "description": (
                    "Capture the complete scrollable page."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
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
            },

            "screenshot_type": {
                "type": "string",
            },

            "selector": {
                "type": [
                    "string",
                    "null",
                ],
            },

            "file_path": {
                "type": "string",
            },

            "file_name": {
                "type": "string",
            },

            "file_size": {
                "type": "integer",
            },

            "full_page": {
                "type": "boolean",
            },

            "status": {
                "type": "string",
                "enum": [
                    "SCREENSHOT_TAKEN",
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
            "file_path",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_HOVER_ACTIVITY = {
    "activity_key": "browser_hover",
    "activity_name": "Browser Hover",
    "category": "browser",
    "description": (
        "Moves the mouse pointer over an element "
        "in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            

            "selector": {
                "type": "string",
                "x-label": "Element Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector of the element "
                    "to hover over."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },

            "force": {
                "type": "boolean",
                "default": False,
                "x-label": "Force",
                "x-widget": "checkbox",
                "description": (
                    "Force the hover even when Playwright "
                    "would normally consider the element "
                    "not actionable."
                ),
            },
        },

        "required": [
            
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

            "force": {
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
                    "HOVERED",
                ],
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

BROWSER_SCROLL_ACTIVITY = {
    "activity_key": "browser_scroll",
    "activity_name": "Browser Scroll",
    "category": "browser",
    "description": (
        "Scrolls the browser page by pixels or "
        "scrolls to a specific element"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            

            "mode": {
                "type": "string",
                "enum": [
                    "pixels",
                    "element"
                ],
                "default": "pixels",
                "x-label": "Scroll Mode",
                "x-widget": "select",
                "description": (
                    "pixels scrolls by an amount; "
                    "element scrolls to a selector."
                ),
            },

            "direction": {
                "type": "string",
                "enum": [
                    "up",
                    "down",
                    "left",
                    "right"
                ],
                "default": "down",
                "x-label": "Direction",
                "x-widget": "select",
            },

            "amount": {
                "type": "integer",
                "minimum": 1,
                "default": 500,
                "x-label": "Scroll Amount (px)",
                "x-widget": "number",
                "description": (
                    "Number of pixels to scroll when "
                    "mode is pixels."
                ),
            },

            "selector": {
                "type": "string",
                "x-label": "Element Selector",
                "x-widget": "text",
                "description": (
                    "Selector of the target element when "
                    "mode is element."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
            
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "session_id": {
                "type": "string",
            },

            "mode": {
                "type": "string",
            },

            "direction": {
                "type": "string",
            },

            "amount": {
                "type": "integer",
            },

            "selector": {
                "type": [
                    "string",
                    "null",
                ],
            },

            "scroll_position": {
                "type": [
                    "object",
                    "null",
                ],
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },

            "status": {
                "type": "string",
            },
        },

        "required": [
            "session_id",
            "mode",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_REFRESH_ACTIVITY = {
    "activity_key": "browser_refresh",
    "activity_name": "Browser Refresh",
    "category": "browser",
    "description": (
        "Refreshes the current browser page "
        "in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            
            "wait_until": {
                "type": "string",
                "enum": [
                    "commit",
                    "domcontentloaded",
                    "load",
                    "networkidle"
                ],
                "default": "load",
                "x-label": "Wait Until",
                "x-widget": "select",
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
            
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

            "wait_until": {
                "type": "string",
            },

            "http_status": {
                "type": [
                    "integer",
                    "null"
                ],
            },

            "status": {
                "type": "string",
                "enum": [
                    "REFRESHED"
                ],
            },
        },

        "required": [
            "session_id",
            "url",
            "status"
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_BACK_ACTIVITY = {
    "activity_key": "browser_back",
    "activity_name": "Browser Back",
    "category": "browser",
    "description": (
        "Navigates the current browser page back "
        "to the previous page in browser history."
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            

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
                "description": (
                    "When navigation should be considered complete."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
            
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "session_id": {
                "type": "string",
            },

            "previous_url": {
                "type": "string",
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },

            "wait_until": {
                "type": "string",
            },

            "http_status": {
                "type": [
                    "integer",
                    "null",
                ],
            },

            "status": {
                "type": "string",
                "enum": [
                    "BACK_NAVIGATED",
                    "NO_HISTORY",
                ],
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

BROWSER_FORWARD_ACTIVITY = {
    "activity_key": "browser_forward",
    "activity_name": "Browser Forward",
    "category": "browser",
    "description": (
        "Navigates the current browser page forward "
        "to the next page in browser history."
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            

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
                "description": (
                    "When navigation should be considered complete."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
            
        ],

        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",

        "properties": {
            "session_id": {
                "type": "string",
            },

            "previous_url": {
                "type": "string",
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },

            "wait_until": {
                "type": "string",
            },

            "http_status": {
                "type": [
                    "integer",
                    "null",
                ],
            },

            "status": {
                "type": "string",
                "enum": [
                    "FORWARD_NAVIGATED",
                    "NO_FORWARD_HISTORY",
                ],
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

BROWSER_GET_ATTRIBUTE_ACTIVITY = {
    "activity_key": "browser_get_attribute",
    "activity_name": "Browser Get Attribute",
    "category": "browser",
    "description": (
        "Gets the value of an HTML attribute from an element "
        "in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "x-runtime-injected-fields": ["session_id"],

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector for the element whose "
                    "attribute should be retrieved."
                ),
            },

            "attribute": {
                "type": "string",
                "x-label": "Attribute",
                "x-widget": "text",
                "description": (
                    "HTML attribute name to retrieve, for example "
                    "href, value, class, id, title, or data-*"
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
                "description": (
                    "Optional activity-specific timeout. If omitted, "
                    "the browser session default timeout is used."
                ),
            },
        },

        "required": [
            "selector",
            "attribute",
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

            "attribute": {
                "type": "string",
            },

            "value": {
                "type": [
                    "string",
                    "null",
                ],
            },

            "status": {
                "type": "string",
                "enum": [
                    "ATTRIBUTE_RETRIEVED",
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
            "attribute",
            "value",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_SET_ATTRIBUTE_ACTIVITY = {
    "activity_key": "browser_set_attribute",
    "activity_name": "Browser Set Attribute",
    "category": "browser",
    "description": (
        "Sets the value of an HTML attribute on an element "
        "in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "x-runtime-injected-fields": ["session_id"],

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector for the element whose "
                    "attribute should be changed."
                ),
            },

            "attribute": {
                "type": "string",
                "x-label": "Attribute",
                "x-widget": "text",
                "description": (
                    "HTML attribute name to set, for example "
                    "href, value, class, id, title, or data-*"
                ),
            },

            "value": {
                "type": "string",
                "x-label": "Value",
                "x-widget": "text",
                "description": (
                    "New value for the HTML attribute."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
                "description": (
                    "Optional activity-specific timeout. If omitted, "
                    "the browser session default timeout is used."
                ),
            },
        },

        "required": [
            "selector",
            "attribute",
            "value",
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

            "attribute": {
                "type": "string",
            },

            "value": {
                "type": [
                    "string",
                    "null",
                ],
            },

            "status": {
                "type": "string",
                "enum": [
                    "ATTRIBUTE_SET",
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
            "attribute",
            "value",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_SELECT_DROPDOWN_ACTIVITY = {
    "activity_key": "browser_select_dropdown",
    "activity_name": "Browser Select Dropdown",
    "category": "browser",
    "description": (
        "Selects an option from a native HTML select element "
        "in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "x-runtime-injected-fields": ["session_id"],

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Dropdown Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector for the HTML select element. "
                    "Example: #country"
                ),
            },

            "select_by": {
                "type": "string",
                "enum": [
                    "value",
                    "label",
                    "index",
                ],
                "default": "value",
                "x-label": "Select By",
                "x-widget": "select",
            },

            "option": {
                "type": "string",
                "x-label": "Option",
                "x-widget": "text",
                "description": (
                    "Option value or visible label. "
                    "Required when Select By is value or label."
                ),
            },

            "index": {
                "type": "integer",
                "minimum": 0,
                "x-label": "Option Index",
                "x-widget": "number",
                "description": (
                    "Zero-based option index. "
                    "Required when Select By is index."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },
        },

        "required": [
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
            "select_by": {
                "type": "string",
            },
            "option": {
                "type": [
                    "string",
                    "null",
                ],
            },
            "index": {
                "type": [
                    "integer",
                    "null",
                ],
            },
            "selected_values": {
                "type": "array",
                "items": {
                    "type": "string",
                },
            },
            "selected_labels": {
                "type": "array",
                "items": {
                    "type": "string",
                },
            },
            "status": {
                "type": "string",
                "enum": [
                    "DROPDOWN_SELECTED",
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
            "select_by",
            "selected_values",
            "selected_labels",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_CHECK_CHECKBOX_ACTIVITY = {
    "activity_key": "browser_check_checkbox",
    "activity_name": "Browser Check Checkbox",
    "category": "browser",
    "description": (
        "Checks a checkbox in an existing browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "x-runtime-injected-fields": ["session_id"],

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Checkbox Selector",
                "x-widget": "text",
                "description": (
                    "Playwright selector for the checkbox. "
                    "Example: #terms or input[type='checkbox']"
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "default": 30000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
            },

            "force": {
                "type": "boolean",
                "default": False,
                "x-label": "Force Check",
                "x-widget": "checkbox",
                "description": (
                    "Force the checkbox operation when normal "
                    "actionability checks prevent it."
                ),
            },
        },

        "required": [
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

            "checked": {
                "type": "boolean",
            },

            "status": {
                "type": "string",
                "enum": [
                    "CHECKED",
                ],
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },

            "force": {
                "type": "boolean",
            },
        },

        "required": [
            "session_id",
            "selector",
            "checked",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BROWSER_UNCHECK_CHECKBOX_ACTIVITY = {
    "activity_key": "browser_uncheck_checkbox",
    "activity_name": "Uncheck Checkbox",
    "category": "browser",
    "description": (
        "Unchecks a checkbox in an existing "
        "browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "properties": {
            "selector": {
                "type": "string",
                "x-label": "Checkbox Selector",
                "x-widget": "text",
                "description": (
                    "Selector of the checkbox to uncheck."
                ),
            },

            "force": {
                "type": "boolean",
                "default": False,
                "x-label": "Force",
                "x-widget": "checkbox",
                "description": (
                    "Force the uncheck operation even "
                    "if the checkbox is not normally actionable."
                ),
            },

            "timeout": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 300000,
                "x-label": "Timeout (ms)",
                "x-widget": "number",
                "description": (
                    "Maximum time to wait for the "
                    "checkbox operation."
                ),
            },
        },

        "required": [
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

            "checked": {
                "type": "boolean",
            },

            "status": {
                "type": "string",
                "enum": [
                    "UNCHECKED",
                ],
            },

            "url": {
                "type": "string",
            },

            "title": {
                "type": "string",
            },

            "force": {
                "type": "boolean",
            },
        },

        "required": [
            "session_id",
            "selector",
            "checked",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


BROWSER_CLOSE_ACTIVITY = {
    "activity_key": "browser_close",
    "activity_name": "Close Browser",
    "category": "browser",
    "description": (
        "Closes an existing Playwright browser session"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",

        "x-runtime-injected-fields": [
            "session_id",
        ],

        "properties": {},

        "required": [],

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
                    "CLOSED",
                ],
            },
        },

        "required": [
            "session_id",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}



# ==============================================================================
# CONTROL-FLOW ACTIVITIES
# ==============================================================================

START_ACTIVITY = {
    "activity_key": "start",
    "activity_name": "Start",
    "category": "control_flow",
    "description": "Entry point for workflow execution",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {"type": "object", "properties": {}, "required": []},
    "output_schema": {
        "type": "object",
        "properties": {"started": {"type": "boolean"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

END_ACTIVITY = {
    "activity_key": "end",
    "activity_name": "End",
    "category": "control_flow",
    "description": "Terminates the current workflow path",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {"result": {"type": "string", "x-label": "Result / Status"}},
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"ended": {"type": "boolean"}, "result": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

IF_ACTIVITY = {
    "activity_key": "if",
    "activity_name": "If Condition",
    "category": "control_flow",
    "description": "Conditionally branches execution based on an expression",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "condition": {
                "type": "string",
                "x-label": "Condition Expression",
                "x-widget": "text",
            }
        },
        "required": ["condition"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"condition_result": {"type": "boolean"}},
        "required": ["condition_result"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

ELSE_ACTIVITY = {
    "activity_key": "else",
    "activity_name": "Else",
    "category": "control_flow",
    "description": "Fallback branch when preceding condition evaluates to false",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {"type": "object", "properties": {}, "required": []},
    "output_schema": {
        "type": "object",
        "properties": {"branch": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

ELSE_IF_ACTIVITY = {
    "activity_key": "else_if",
    "activity_name": "Else If Condition",
    "category": "control_flow",
    "description": "Chained conditional branch when prior condition is false",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "condition": {
                "type": "string",
                "x-label": "Condition Expression",
                "x-widget": "text",
            }
        },
        "required": ["condition"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"condition_result": {"type": "boolean"}},
        "required": ["condition_result"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

SWITCH_ACTIVITY = {
    "activity_key": "switch",
    "activity_name": "Switch",
    "category": "control_flow",
    "description": "Multi-branch dispatch based on expression value matching case handles",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "x-label": "Switch Value / Expression",
                "x-widget": "text",
            },
            "cases": {
                "type": "array",
                "items": {"type": "string"},
                "x-label": "Cases",
            },
        },
        "required": ["expression"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"matched_case": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

FOR_EACH_ACTIVITY = {
    "activity_key": "for_each",
    "activity_name": "For Each",
    "category": "control_flow",
    "description": "Iterates over each item in a collection or list",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "collection": {
                "type": "string",
                "x-label": "Collection / Array (e.g. {{node.data.items}})",
                "x-widget": "text",
            },
            "item_variable": {
                "type": "string",
                "x-label": "Item Variable Name (default: currentItem)",
                "x-widget": "text",
            },
            "index_variable": {
                "type": "string",
                "x-label": "Index Variable Name (default: currentIndex)",
                "x-widget": "text",
            },
        },
        "required": ["collection"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"iterations": {"type": "integer"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

FOR_EACH_ROW_ACTIVITY = {
    "activity_key": "for_each_row",
    "activity_name": "For Each Row",
    "category": "control_flow",
    "description": "Iterates over rows of tabular or data table records",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "collection": {
                "type": "string",
                "x-label": "Table Rows / Dataset",
                "x-widget": "text",
            },
            "row_variable": {
                "type": "string",
                "x-label": "Row Variable Name (default: currentRow)",
                "x-widget": "text",
            },
        },
        "required": ["collection"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"total_rows": {"type": "integer"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

WHILE_ACTIVITY = {
    "activity_key": "while",
    "activity_name": "While Loop",
    "category": "control_flow",
    "description": "Executes body while condition evaluates to true (pre-check)",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "condition": {
                "type": "string",
                "x-label": "Condition Expression",
                "x-widget": "text",
            },
            "max_iterations": {
                "type": "integer",
                "x-label": "Max Iterations (default: 1000)",
            },
        },
        "required": ["condition"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"iterations": {"type": "integer"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DO_WHILE_ACTIVITY = {
    "activity_key": "do_while",
    "activity_name": "Do While Loop",
    "category": "control_flow",
    "description": "Executes body once then repeats while condition is true (post-check)",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "condition": {
                "type": "string",
                "x-label": "Condition Expression",
                "x-widget": "text",
            },
            "max_iterations": {
                "type": "integer",
                "x-label": "Max Iterations (default: 1000)",
            },
        },
        "required": ["condition"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"iterations": {"type": "integer"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

REPEAT_ACTIVITY = {
    "activity_key": "repeat",
    "activity_name": "Repeat",
    "category": "control_flow",
    "description": "Repeats a sequence a fixed number of times",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "count": {
                "type": "integer",
                "x-label": "Iteration Count",
                "x-widget": "number",
            },
            "index_variable": {
                "type": "string",
                "x-label": "Index Variable Name (default: currentIndex)",
                "x-widget": "text",
            },
        },
        "required": ["count"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"completed_iterations": {"type": "integer"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

BREAK_ACTIVITY = {
    "activity_key": "break",
    "activity_name": "Break",
    "category": "control_flow",
    "description": "Immediately terminates the nearest enclosing loop",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {"type": "object", "properties": {}, "required": []},
    "output_schema": {
        "type": "object",
        "properties": {"signal": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

CONTINUE_ACTIVITY = {
    "activity_key": "continue",
    "activity_name": "Continue",
    "category": "control_flow",
    "description": "Skips remainder of current loop iteration and advances to next",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {"type": "object", "properties": {}, "required": []},
    "output_schema": {
        "type": "object",
        "properties": {"signal": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

SEQUENCE_ACTIVITY = {
    "activity_key": "sequence",
    "activity_name": "Sequence",
    "category": "control_flow",
    "description": "Executes child steps sequentially in order",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {"description": {"type": "string", "x-label": "Description"}},
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"executed": {"type": "boolean"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

PARALLEL_ACTIVITY = {
    "activity_key": "parallel",
    "activity_name": "Parallel",
    "category": "control_flow",
    "description": "Forks and executes multiple branches concurrently then joins",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {"description": {"type": "string", "x-label": "Description"}},
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"executed": {"type": "boolean"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DELAY_ACTIVITY = {
    "activity_key": "delay",
    "activity_name": "Delay",
    "category": "control_flow",
    "description": "Pauses workflow execution using deterministic Temporal timer",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "duration": {
                "type": "number",
                "x-label": "Duration (seconds)",
                "x-widget": "number",
            }
        },
        "required": ["duration"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"delayed_seconds": {"type": "number"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

TIMEOUT_ACTIVITY = {
    "activity_key": "timeout",
    "activity_name": "Timeout",
    "category": "control_flow",
    "description": "Sets an execution timeout constraint for scoped downstream execution",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "timeout": {
                "type": "number",
                "x-label": "Timeout Limit (seconds)",
                "x-widget": "number",
            }
        },
        "required": ["timeout"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"timeout_seconds": {"type": "number"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

TRY_ACTIVITY = {
    "activity_key": "try",
    "activity_name": "Try",
    "category": "control_flow",
    "description": "Error handling block: monitors enclosed execution for exceptions",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {"description": {"type": "string", "x-label": "Description"}},
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

CATCH_ACTIVITY = {
    "activity_key": "catch",
    "activity_name": "Catch",
    "category": "control_flow",
    "description": "Executes when an exception occurs inside the corresponding Try block",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "error_variable": {
                "type": "string",
                "x-label": "Error Variable Name (default: error)",
                "x-widget": "text",
            }
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"caught_error": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

FINALLY_ACTIVITY = {
    "activity_key": "finally",
    "activity_name": "Finally",
    "category": "control_flow",
    "description": "Executes cleanup logic always, regardless of Try success or Catch failure",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {"description": {"type": "string", "x-label": "Description"}},
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"executed": {"type": "boolean"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

THROW_ACTIVITY = {
    "activity_key": "throw",
    "activity_name": "Throw",
    "category": "control_flow",
    "description": "Explicitly raises a workflow error",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "error": {
                "type": "string",
                "x-label": "Error Message",
                "x-widget": "text",
            }
        },
        "required": ["error"],
    },
    "output_schema": {
        "type": "object",
        "properties": {"error": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

RETHROW_ACTIVITY = {
    "activity_key": "rethrow",
    "activity_name": "Rethrow",
    "category": "control_flow",
    "description": "Rethrows the current exception from inside a Catch block",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {"type": "object", "properties": {}, "required": []},
    "output_schema": {"type": "object", "properties": {}, "required": []},
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

LOG_MESSAGE_ACTIVITY = {
    "activity_key": "log_message",
    "activity_name": "Log Message",
    "category": "control_flow",
    "description": "Resolves template variables and logs a message at info/warn/error level",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "message": {
                "type": "string",
                "x-label": "Log Message (supports {{template}})",
                "x-widget": "text",
            },
            "level": {
                "type": "string",
                "enum": ["info", "warning", "error"],
                "x-label": "Log Level",
                "x-widget": "select",
            },
        },
        "required": ["message"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "message": {"type": "string"},
            "level": {"type": "string"},
        },
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

COMMENT_ACTIVITY = {
    "activity_key": "comment",
    "activity_name": "Comment",
    "category": "control_flow",
    "description": "Non-executable documentation annotation node",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "comment": {
                "type": "string",
                "x-label": "Comment Note",
                "x-widget": "textarea",
            }
        },
        "required": [],
    },
    "output_schema": {
        "type": "object",
        "properties": {"comment": {"type": "string"}},
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

INVOKE_WORKFLOW_ACTIVITY = {
    "activity_key": "invoke_workflow",
    "activity_name": "Invoke Workflow",
    "category": "control_flow",
    "description": "Invokes a child workflow and awaits its output",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "target_workflow": {
                "type": "string",
                "x-label": "Target Workflow ID or Key",
                "x-widget": "text",
            },
            "input_data": {
                "type": "object",
                "x-label": "Workflow Input Data",
            },
        },
        "required": ["target_workflow"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "result": {"type": "object"},
        },
        "required": [],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


# ==============================================================================
# VARIABLE ACTIVITIES
# ==============================================================================


DECLARED_VARIABLE_ACTIVITY = {
    "activity_key": "declared_variable",
    "activity_name": "Declared Variable",
    "category": "variable",
    "description": (
        "Declares one or more variables that can be used "
        "by downstream workflow activities"
    ),
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "variables": {
                "type": "array",
                "x-label": "Variables",
                "x-widget": "repeatable",

                # Frontend UI behavior
                "x-add-button": True,
                "x-add-button-label": "Add Variable",
                "x-delete-button": True,
                "x-delete-icon": "delete",

                # Optional frontend behavior
                "x-item-label": "Variable",
                "x-min-items": 1,

                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "x-label": "Variable Name",
                            "x-widget": "text",
                            "x-placeholder": "Enter variable name",
                        },
                        "value": {
                            "type": "string",
                            "x-label": "Value",
                            "x-widget": "text",
                            "x-placeholder": "Enter value",
                        },
                    },
                    "required": ["name", "value"],
                    "additionalProperties": False,
                },

                "minItems": 1,
            }
        },
        "required": ["variables"],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "variables": {
                "type": "object",
                "x-label": "Declared Variables",
            }
        },
        "required": ["variables"],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

GET_VARIABLE_ACTIVITY = {
    "activity_key": "get_variable",
    "activity_name": "Get Variable",
    "category": "variable",
    "description": "Gets the current value of an existing workflow variable",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
                "x-widget": "text",
                "x-placeholder": "Enter variable name",
                "description": "Name of the existing workflow variable.",
            }
        },
        "required": ["name"],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
            },
            "value": {
                "type": [
                    "string",
                    "number",
                    "integer",
                    "boolean",
                    "object",
                    "array",
                    "null",
                ],
                "x-label": "Value",
                "description": "Current value of the requested variable.",
            },
        },
        "required": ["name", "value"],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


SET_VARIABLE_ACTIVITY = {
    "activity_key": "set_variable",
    "activity_name": "Set Variable",
    "category": "variable",
    "description": "Updates the value of an existing workflow variable",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
                "x-widget": "text",
                "x-placeholder": "Enter variable name",
                "description": "Name of the variable to update.",
            },
            "value": {
                "type": "string",
                "x-label": "New Value",
                "x-widget": "text",
                "x-placeholder": "Enter new value",
                "description": "New value for the existing variable.",
            },
        },
        "required": ["name", "value"],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
            },
            "old_value": {
                "type": [
                    "string",
                    "number",
                    "integer",
                    "boolean",
                    "object",
                    "array",
                    "null",
                ],
                "x-label": "Previous Value",
            },
            "value": {
                "type": [
                    "string",
                    "number",
                    "integer",
                    "boolean",
                    "object",
                    "array",
                    "null",
                ],
                "x-label": "Updated Value",
            },
            "status": {
                "type": "string",
                "enum": ["UPDATED"],
                "x-label": "Status",
            },
        },
        "required": ["name", "old_value", "value", "status"],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


INCREMENT_VARIABLE_ACTIVITY = {
    "activity_key": "increment_variable",
    "activity_name": "Increment Variable",
    "category": "variable",
    "description": "Increments the numeric value of an existing workflow variable",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
                "x-widget": "text",
                "x-placeholder": "Enter variable name",
                "description": "Name of the existing numeric variable.",
            },
            "amount": {
                "type": "number",
                "default": 1,
                "minimum": 0,
                "exclusiveMinimum": True,
                "x-label": "Increment Amount",
                "x-widget": "number",
                "description": "Amount to add. Defaults to 1.",
            },
        },
        "required": ["name"],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
            },
            "old_value": {
                "type": "number",
                "x-label": "Previous Value",
            },
            "increment_by": {
                "type": "number",
                "x-label": "Increment Amount",
            },
            "value": {
                "type": "number",
                "x-label": "Updated Value",
            },
            "status": {
                "type": "string",
                "enum": ["UPDATED"],
                "x-label": "Status",
            },
        },
        "required": [
            "name",
            "old_value",
            "increment_by",
            "value",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}


DECREMENT_VARIABLE_ACTIVITY = {
    "activity_key": "decrement_variable",
    "activity_name": "Decrement Variable",
    "category": "variable",
    "description": "Decrements the numeric value of an existing workflow variable",
    "version": "1.0",
    "executor_type": "temporal",

    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
                "x-widget": "text",
                "x-placeholder": "Enter variable name",
                "description": "Name of the existing numeric variable.",
            },
            "amount": {
                "type": "number",
                "default": 1,
                "minimum": 0,
                "exclusiveMinimum": True,
                "x-label": "Decrement Amount",
                "x-widget": "number",
                "description": "Amount to subtract. Defaults to 1.",
            },
        },
        "required": ["name"],
        "additionalProperties": False,
    },

    "output_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "x-label": "Variable Name",
            },
            "old_value": {
                "type": "number",
                "x-label": "Previous Value",
            },
            "decrement_by": {
                "type": "number",
                "x-label": "Decrement Amount",
            },
            "value": {
                "type": "number",
                "x-label": "Updated Value",
            },
            "status": {
                "type": "string",
                "enum": ["UPDATED"],
                "x-label": "Status",
            },
        },
        "required": [
            "name",
            "old_value",
            "decrement_by",
            "value",
            "status",
        ],
    },

    "config_schema": None,
    "is_active": True,
    "created_by": None,
}





# ---------------------------------------------------------------------------
# Database Activities
# ---------------------------------------------------------------------------

_DB_COMMON_INPUTS = {
    "database": {
        "type": "string",
        "x-label": "Database (optional)",
        "x-widget": "text",
        "description": "Override the connection's database on the same server",
    },
    "timeout": {
        "type": "integer",
        "x-label": "Timeout (seconds)",
        "x-widget": "number",
        "default": 30,
        "description": "Statement timeout, max 300 seconds",
    },
}

DB_CONNECTION_ACTIVITY = {
    "activity_key": "db_connection",
    "activity_name": "Database Connection",
    "category": "database",
    "description": "Verifies and stores database credentials (PostgreSQL) for downstream database activities",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "connection_name": {
                "type": "string",
                "x-label": "Connection Name",
                "x-widget": "text",
            },
            "db_type": {
                "type": "string",
                "enum": ["postgresql"],
                "default": "postgresql",
                "x-label": "Database Type",
                "x-widget": "select",
            },
            "host": {
                "type": "string",
                "x-label": "Host",
                "x-widget": "text",
            },
            "port": {
                "type": "integer",
                "default": 5432,
                "x-label": "Port",
                "x-widget": "number",
            },
            "database": {
                "type": "string",
                "x-label": "Database",
                "x-widget": "text",
            },
            "username": {
                "type": "string",
                "x-label": "Username",
                "x-widget": "text",
            },
            "password": {
                "type": "string",
                "x-label": "Password",
                "x-widget": "password",
            },
            "ssl_mode": {
                "type": "string",
                "enum": ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"],
                "x-label": "SSL Mode (optional)",
                "x-widget": "select",
            },
            "owner_email": {
                "type": "string",
                "x-label": "Owner Email (optional)",
                "x-widget": "email",
            },
        },
        "required": ["connection_name", "host", "database", "username", "password"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "connection_id": {"type": "integer", "x-label": "Connection ID"},
            "connection_name": {"type": "string", "x-label": "Connection Name"},
            "db_type": {"type": "string", "x-label": "Database Type"},
            "host": {"type": "string", "x-label": "Host"},
            "port": {"type": "integer", "x-label": "Port"},
            "database": {"type": "string", "x-label": "Database"},
            "username": {"type": "string", "x-label": "Username"},
            "server_version": {"type": "string", "x-label": "Server Version"},
            "reused": {"type": "boolean", "x-label": "Reused Existing"},
        },
        "required": ["connection_id", "db_type", "database"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DB_QUERY_ACTIVITY = {
    "activity_key": "db_query",
    "activity_name": "Database Query",
    "category": "database",
    "description": (
        "Runs a read-only SELECT query on the upstream database connection. "
        "Reference values as :name in the query and set them in Parameters."
    ),
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "x-label": "SQL Query",
                "x-widget": "textarea",
                "description": "e.g. SELECT id, status FROM orders WHERE status = :status",
            },
            "params": {
                "type": "object",
                "x-label": "Parameters",
                "x-widget": "key-value",
                "description": "Values for :name placeholders, e.g. status = pending",
            },
            "max_rows": {
                "type": "integer",
                "x-label": "Max Rows",
                "x-widget": "number",
                "default": 1000,
                "description": "Maximum rows returned, up to 10000",
            },
            **_DB_COMMON_INPUTS,
        },
        "required": ["query"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "rows": {"type": "array", "x-label": "Rows"},
            "row_count": {"type": "integer", "x-label": "Row Count"},
            "columns": {"type": "array", "x-label": "Columns"},
            "truncated": {"type": "boolean", "x-label": "Truncated"},
            "first_row": {"type": "object", "x-label": "First Row"},
        },
        "required": ["rows", "row_count"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DB_EXECUTE_ACTIVITY = {
    "activity_key": "db_execute",
    "activity_name": "Database Execute",
    "category": "database",
    "description": (
        "Runs an INSERT, UPDATE or DELETE statement on the upstream database "
        "connection. Reference values as :name and set them in Parameters."
    ),
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "x-label": "SQL Statement",
                "x-widget": "textarea",
                "description": "e.g. UPDATE orders SET status = :status WHERE id = :id",
            },
            "params": {
                "type": "object",
                "x-label": "Parameters",
                "x-widget": "key-value",
            },
            "allow_ddl": {
                "type": "boolean",
                "x-label": "Allow DDL (CREATE / DROP / ALTER / TRUNCATE)",
                "x-widget": "checkbox",
                "default": False,
            },
            **_DB_COMMON_INPUTS,
        },
        "required": ["query"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "rows_affected": {"type": "integer", "x-label": "Rows Affected"},
            "returning": {"type": "array", "x-label": "Returned Rows"},
            "statement_type": {"type": "string", "x-label": "Statement Type"},
        },
        "required": ["rows_affected"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DB_INSERT_ROWS_ACTIVITY = {
    "activity_key": "db_insert_rows",
    "activity_name": "Database Insert Rows",
    "category": "database",
    "description": "Inserts a list of rows into a table without writing SQL",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "table": {
                "type": "string",
                "x-label": "Table",
                "x-widget": "text",
                "description": "table or schema.table",
            },
            "rows": {
                "type": "array",
                "x-label": "Rows (JSON)",
                "x-widget": "textarea",
                "description": 'List of objects, e.g. [{"name": "A", "qty": 2}] or {{node.data.rows}}',
            },
            "on_conflict": {
                "type": "string",
                "enum": ["error", "ignore", "update"],
                "default": "error",
                "x-label": "On Conflict",
                "x-widget": "select",
            },
            "conflict_columns": {
                "type": "string",
                "x-label": "Conflict Columns",
                "x-widget": "text",
                "description": "Comma separated, e.g. id (required for update)",
            },
            **_DB_COMMON_INPUTS,
        },
        "required": ["table", "rows"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "inserted_count": {"type": "integer", "x-label": "Inserted Count"},
            "input_count": {"type": "integer", "x-label": "Input Count"},
        },
        "required": ["inserted_count"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DB_UPDATE_ROWS_ACTIVITY = {
    "activity_key": "db_update_rows",
    "activity_name": "Database Update Rows",
    "category": "database",
    "description": "Updates rows matching the conditions without writing SQL",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "table": {
                "type": "string",
                "x-label": "Table",
                "x-widget": "text",
                "description": "table or schema.table",
            },
            "values": {
                "type": "object",
                "x-label": "Set Values (JSON)",
                "x-widget": "textarea",
                "description": 'e.g. {"status": "done"}',
            },
            "where": {
                "type": "object",
                "x-label": "Where (JSON)",
                "x-widget": "textarea",
                "description": 'Equality conditions, e.g. {"id": 42}. A list means IN, null means IS NULL',
            },
            **_DB_COMMON_INPUTS,
        },
        "required": ["table", "values", "where"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "rows_affected": {"type": "integer", "x-label": "Rows Affected"},
        },
        "required": ["rows_affected"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}

DB_DELETE_ROWS_ACTIVITY = {
    "activity_key": "db_delete_rows",
    "activity_name": "Database Delete Rows",
    "category": "database",
    "description": "Deletes rows matching the conditions without writing SQL",
    "version": "1.0",
    "executor_type": "temporal",
    "input_schema": {
        "type": "object",
        "properties": {
            "table": {
                "type": "string",
                "x-label": "Table",
                "x-widget": "text",
                "description": "table or schema.table",
            },
            "where": {
                "type": "object",
                "x-label": "Where (JSON)",
                "x-widget": "textarea",
                "description": 'Equality conditions, e.g. {"status": "cancelled"}. Must not be empty',
            },
            **_DB_COMMON_INPUTS,
        },
        "required": ["table", "where"],
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "rows_affected": {"type": "integer", "x-label": "Rows Affected"},
        },
        "required": ["rows_affected"],
    },
    "config_schema": None,
    "is_active": True,
    "created_by": None,
}



ACTIVITIES = [
    EMAIL_CONNECTION_ACTIVITY,
    EMAIL_SEND_ACTIVITY,
    EMAIL_RECEIVE_ACTIVITY,
    EMAIL_REPLY_ACTIVITY,
    EMAIL_FORWARD_ACTIVITY,
    EMAIL_MOVE_ACTIVITY,
    EMAIL_DELETE_ACTIVITY,
    EMAIL_MARK_READ_ACTIVITY,
    HTTP_API_REQUEST_ACTIVITY,
    S3_CONNECTION_ACTIVITY,
    S3_UPLOAD_ACTIVITY,
    S3_DOWNLOAD_ACTIVITY,
    S3_LIST_OBJECTS_ACTIVITY,
    S3_DELETE_OBJECT_ACTIVITY,
    S3_PRESIGNED_URL_ACTIVITY,
    S3_GET_OBJECT_ACTIVITY,
    S3_COPY_OBJECT_ACTIVITY, 
    # Browser activities
    BROWSER_OPEN_ACTIVITY,
    BROWSER_NAVIGATE_ACTIVITY,
    BROWSER_CLICK_ACTIVITY, 
    BROWSER_TYPE_ACTIVITY,
    BROWSER_FIND_ELEMENT_ACTIVITY,
    BROWSER_DOUBLE_CLICK_ACTIVITY,
    BROWSER_CLEAR_TEXT_ACTIVITY,
    BROWSER_GET_TEXT_ACTIVITY,
    BROWSER_UPLOAD_FILE_ACTIVITY,
    BROWSER_DOWNLOAD_FILE_ACTIVITY,
    BROWSER_SCREENSHOT_ACTIVITY,
    BROWSER_HOVER_ACTIVITY,
    BROWSER_SCROLL_ACTIVITY,
    BROWSER_REFRESH_ACTIVITY,
    BROWSER_BACK_ACTIVITY,
    BROWSER_FORWARD_ACTIVITY,
    BROWSER_GET_ATTRIBUTE_ACTIVITY,
    BROWSER_SET_ATTRIBUTE_ACTIVITY,
    BROWSER_SELECT_DROPDOWN_ACTIVITY,
    BROWSER_CHECK_CHECKBOX_ACTIVITY,
    BROWSER_UNCHECK_CHECKBOX_ACTIVITY, 
    BROWSER_CLOSE_ACTIVITY,

    # PDF activities
    MERGE_PDF_ACTIVITY,
    SPLIT_PDF_ACTIVITY,
    DELETE_PAGES_ACTIVITY,
    ADD_PAGES_ACTIVITY,
    COMPRESS_PDF_ACTIVITY,
    PROTECT_PDF_ACTIVITY,
    UNLOCK_PDF_ACTIVITY,
    CONVERT_PDF_ACTIVITY,
    PDF_TO_WORD_ACTIVITY,
    PDF_TO_EXCEL_ACTIVITY,
    PDF_TO_IMAGE_ACTIVITY,
    WORD_TO_PDF_ACTIVITY,
    SEARCH_PDF_ACTIVITY,
    GET_PDF_METADATA_ACTIVITY,
    DIGITAL_SIGNATURE_ACTIVITY,
    WATERMARK_PDF_ACTIVITY,
    STAMP_PDF_ACTIVITY,
    CREATE_PDF_ACTIVITY,
    # Control-Flow Activities
    START_ACTIVITY,
    END_ACTIVITY,
    IF_ACTIVITY,
    ELSE_ACTIVITY,
    ELSE_IF_ACTIVITY,
    SWITCH_ACTIVITY,
    FOR_EACH_ACTIVITY,
    FOR_EACH_ROW_ACTIVITY,
    WHILE_ACTIVITY,
    DO_WHILE_ACTIVITY,
    REPEAT_ACTIVITY,
    BREAK_ACTIVITY,
    CONTINUE_ACTIVITY,
    SEQUENCE_ACTIVITY,
    PARALLEL_ACTIVITY,
    DELAY_ACTIVITY,
    TIMEOUT_ACTIVITY,
    TRY_ACTIVITY,
    CATCH_ACTIVITY,
    FINALLY_ACTIVITY,
    THROW_ACTIVITY,
    RETHROW_ACTIVITY,
    LOG_MESSAGE_ACTIVITY,
    COMMENT_ACTIVITY,
    INVOKE_WORKFLOW_ACTIVITY,

    #Variable Activities
    DECLARED_VARIABLE_ACTIVITY,
    GET_VARIABLE_ACTIVITY,
    SET_VARIABLE_ACTIVITY,
    INCREMENT_VARIABLE_ACTIVITY,
    DECREMENT_VARIABLE_ACTIVITY,

    # Database Activities
    DB_CONNECTION_ACTIVITY,
    DB_QUERY_ACTIVITY,
    DB_EXECUTE_ACTIVITY,
    DB_INSERT_ROWS_ACTIVITY,
    DB_UPDATE_ROWS_ACTIVITY,
    DB_DELETE_ROWS_ACTIVITY,
]

# ACTIVITIES = [EMAIL_CONNECTION_ACTIVITY, EMAIL_SEND_ACTIVITY, HTTP_API_REQUEST_ACTIVITY, S3_CONNECTION_ACTIVITY,
#     S3_UPLOAD_ACTIVITY,
#     S3_DOWNLOAD_ACTIVITY,
#     S3_LIST_OBJECTS_ACTIVITY,
#     S3_DELETE_OBJECT_ACTIVITY,
#     S3_GET_OBJECT_ACTIVITY,
#     S3_COPY_OBJECT_ACTIVITY, 
#     BROWSER_OPEN_ACTIVITY, BROWSER_NAVIGATE_ACTIVITY, BROWSER_CLICK_ACTIVITY, BROWSER_TYPE_ACTIVITY]



async def seed() -> None:
    async with SessionLocal() as db:
        for data in ACTIVITIES:
            existing = await db.scalar(
                select(WorkflowActivity).where(
                    WorkflowActivity.activity_key == data["activity_key"]
                )
            )

            if existing is not None:
                changed_fields = [
                    field for field, value in data.items()
                    if getattr(existing, field) != value
                ]

                if changed_fields:
                    for field in changed_fields:
                        setattr(existing, field, data[field])
                    print(f"Updated: {data['activity_key']} (changed: {', '.join(changed_fields)})")
                else:
                    print(f"Unchanged: {data['activity_key']}")
            else:
                db.add(WorkflowActivity(**data))
                print(f"Created: {data['activity_key']}")

        await db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
    print('hello Arif')