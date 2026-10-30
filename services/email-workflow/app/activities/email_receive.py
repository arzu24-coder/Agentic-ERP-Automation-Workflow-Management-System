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


class EmailReceiveActivity(
    BaseActivity
):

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

        connection_id = config.get(
            "connection_id"
        )

        provider = config.get(
            "provider"
        )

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
        # 3. Convert flat frontend fields into internal search
        #    configuration.
        # ---------------------------------------------------------

        search = {
            "subject_contains": config.get(
                "subject_contains"
            ),
            "from_email": config.get(
                "from"
            ),
            "body_contains": config.get(
                "body_contains"
            ),
            "has_attachment": config.get("has_attachment"),
        }

        # Remove fields that were not provided.
        search = {
            key: value
            for key, value in search.items()
            if value is not None
        }

        # ---------------------------------------------------------
        # 4. Convert flat frontend fields into internal
        #    attachment configuration.
        # ---------------------------------------------------------

        attachment = {
            "download": config.get("download_attachments", True),
            "file_type": config.get(
                "attachment_file_type",
                "any",
            ),
            "filename_contains": config.get(
                "attachment_name_contains"
            ),
            "download_path": config.get(
                "download_path"
            ),
        }

        # ---------------------------------------------------------
        # 5. Execute mailbox operation.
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
        # 6. Standard activity response (with generic key-value parsing).
        # ---------------------------------------------------------
        for msg in messages:
            if isinstance(msg, dict):
                # Clean sender email address from "From" header
                from_hdr = msg.get("from") or ""
                if from_hdr:
                    _, clean_email = email.utils.parseaddr(from_hdr)
                    if clean_email:
                        msg["sender_email"] = clean_email

                # Dynamically parse any "key: value" or "key = value" lines from body_text
                body_txt = msg.get("body_text") or ""
                if body_txt:
                    for line in body_txt.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        m = re.match(r"^([A-Za-z0-9_\s-]+?)\s*[:=]\s*(.+)$", line)
                        if m:
                            k_raw = m.group(1).strip()
                            v_raw = m.group(2).strip()
                            k_norm = k_raw.lower().replace(" ", "_").replace("-", "_")
                            if k_norm and v_raw and k_norm not in msg:
                                msg[k_norm] = v_raw

        return build_result(
            True,
            data={
                "messages": messages,
                "count": len(messages),
            },
            activity_key=self.activity_key,
        )