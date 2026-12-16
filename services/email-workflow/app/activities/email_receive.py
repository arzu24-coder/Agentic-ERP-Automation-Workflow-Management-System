
"""Receive Email activity."""

import email.utils
import re
from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import (
    receive_emails,
)


class EmailReceiveActivity(BaseActivity):

    activity_key = "email_receive"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # ---------------------------------------------------------
        # 1. Connection information is injected by the workflow
        #    engine from the upstream email_connection node.
        # ---------------------------------------------------------

        connection_id = config.get("connection_id")
        provider = config.get("provider")

        if connection_id is None:
            return build_result(
                False,
                error=(
                    "email_receive requires an "
                    "email_connection"
                ),
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error=(
                    "Email provider was not provided "
                    "by email_connection"
                ),
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 2. Load email connection from database.
        # ---------------------------------------------------------

        async with SessionLocal() as db:
            connection = await db.get(
                EmailConnection,
                connection_id,
            )

        if connection is None:
            return build_result(
                False,
                error=(
                    f"Email connection "
                    f"{connection_id!r} not found"
                ),
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 3. Convert frontend fields into internal search config.
        # ---------------------------------------------------------

        search = {
            "subject_contains": config.get(
                "subject_contains"
            ),
            "from_email": config.get("from"),
            "body_contains": config.get(
                "body_contains"
            ),
            "has_attachment": config.get(
                "has_attachment"
            ),
        }

        search = {
            key: value
            for key, value in search.items()
            if value is not None
        }

        # ---------------------------------------------------------
        # 4. Attachment configuration.
        #
        # Attachments are uploaded directly to the backend-
        # configured S3 bucket:
        #
        # Bucket: the-doc-forensics (use your actual configured
        # bucket name: the-doc-forensics or the-doc-forensics
        # only after verifying the spelling in AWS).
        # Prefix: workflow/
        #
        # No S3 connection ID or local download path is needed.
        # ---------------------------------------------------------

        attachment = {
            "download": config.get(
                "download_attachments",
                True,
            ),
            "file_type": config.get(
                "attachment_file_type",
                "any",
            ),
            "filename_contains": config.get(
                "attachment_name_contains"
            ),
        }

        # ---------------------------------------------------------
        # 5. Execute mailbox operation.
        #
        # receive_emails handles attachment retrieval and S3
        # upload using the backend S3 configuration.
        # ---------------------------------------------------------

        try:
            messages = await receive_emails(
                connection=connection,
                provider=provider,
                folder=config.get("folder") or "INBOX",
                search=search,
                attachment=attachment,
                limit=config.get("limit"),
            )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    f"Failed to receive email: {exc}"
                ),
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 6. Process sender email and email body key-value pairs.
        # ---------------------------------------------------------

        for msg in messages:

            if not isinstance(msg, dict):
                continue

            # Extract clean sender email address.
            from_hdr = msg.get("from") or ""

            if from_hdr:
                _, clean_email = email.utils.parseaddr(
                    from_hdr
                )

                if clean_email:
                    msg["sender_email"] = clean_email

            # Dynamically parse key-value lines from body_text.
            body_txt = msg.get("body_text") or ""

            if body_txt:
                for line in body_txt.splitlines():

                    line = line.strip()

                    if not line:
                        continue

                    match = re.match(
                        r"^([A-Za-z0-9_\s-]+?)\s*[:=]\s*(.+)$",
                        line,
                    )

                    if not match:
                        continue

                    key_raw = match.group(1).strip()
                    value_raw = match.group(2).strip()

                    key_normalized = (
                        key_raw.lower()
                        .replace(" ", "_")
                        .replace("-", "_")
                    )

                    if (
                        key_normalized
                        and value_raw
                        and key_normalized not in msg
                    ):
                        msg[key_normalized] = value_raw

        # ---------------------------------------------------------
        # 7. Return standard activity response.
        #
        # Each successfully uploaded attachment contains:
        # storage_type, bucket, object_key, s3_uri,
        # size_bytes and upload_status.
        # ---------------------------------------------------------

        return build_result(
            True,
            data={
                "messages": messages,
                "count": len(messages),
            },
            activity_key=self.activity_key,
        )
