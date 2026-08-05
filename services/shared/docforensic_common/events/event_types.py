"""RabbitMQ event type constants.

Central registry of all inter-service events so publishers and
consumers reference the same string keys.
"""

from __future__ import annotations

# auth-service → all services (tenant provisioning)
TENANT_SCHEMA_CREATED = "tenant.schema_created"

# storage-service → trigger-service
STORAGE_NEW_FILE_DETECTED = "storage.new_file_detected"

# trigger-service → document-service
TRIGGER_PROCESS_DOCUMENT = "trigger.process_document"

# document-service → notification-service
DOCUMENT_OCR_COMPLETE = "document.ocr_complete"
DOCUMENT_CREDITS_DEPLETED = "document.credits_depleted"
DOCUMENT_HITL_REQUIRED = "document.hitl_required"

# auth-service → notification-service
AUTH_USER_REGISTERED = "auth.user_registered"

# notification-service (consumed)
NOTIFICATION_SEND_EMAIL = "notification.send_email"
NOTIFICATION_SEND_PUSH = "notification.send_push"
