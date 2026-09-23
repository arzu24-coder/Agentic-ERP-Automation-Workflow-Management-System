"""Move Email activity.

Moves one or more messages (each resolved by its RFC822 ``message_id``) from
their folder/label to ``dest_folder``. Accepts ``messages`` — a single
message object or a list of them, auto-injected from the nearest upstream
``email_receive`` node's output — plus ``dest_folder``, the only
user-authored field (there's nothing else to derive: unlike reply/forward,
a move has no recipients, subject, or body). Uses IMAP ``MOVE`` where
supported, otherwise ``COPY`` + delete. A single legacy ``message_id``/
``folder`` pair is still accepted for backward compatibility.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailMoveActivity(BaseActivity):

    activity_key = "email_move"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        payload = {**config, **input_data}

        connection_id = config.get("connection_id")
        provider = config.get("provider")

        if connection_id is None:
            return build_result(
                False,
                error="email_move requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
                activity_key=self.activity_key,
            )

        dest_folder = payload.get("dest_folder")
        if not dest_folder:
            return build_result(
                False,
                error="'dest_folder' is required for email_move",
                activity_key=self.activity_key,
            )

        messages = self._normalize_messages(payload)
        if not messages:
            return build_result(
                False,
                error=(
                    "email_move requires an upstream email_receive "
                    "node with at least one matching message (or a "
                    "legacy 'message_id')"
                ),
                activity_key=self.activity_key,
            )

        async with SessionLocal() as db:
            connection = await db.get(EmailConnection, connection_id)

        if connection is None:
            return build_result(
                False,
                error=f"Email connection {connection_id!r} not found",
                activity_key=self.activity_key,
            )

        try:
            connector = get_connector(provider, connection)
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to resolve email connector: {exc}",
                activity_key=self.activity_key,
            )

        moves: list[dict[str, Any]] = []
        success_count = 0

        for message in messages:
            message_id = message["message_id"]
            folder = message["folder"]
            try:
                data = await connector.move_message(
                    folder,
                    message_id,
                    dest_folder,
                )
            except Exception as exc:
                moves.append(
                    {
                        "message_id": message_id,
                        "success": False,
                        "error": f"Failed to move email: {exc}",
                    }
                )
                continue

            success_count += 1
            moves.append(
                {
                    "message_id": message_id,
                    "success": True,
                    "data": data,
                }
            )

        return build_result(
            success_count > 0,
            data={
                "moves": moves,
                "count": len(moves),
                "success_count": success_count,
            },
            error=None if success_count > 0 else "All moves failed",
            activity_key=self.activity_key,
        )

    @staticmethod
    def _normalize_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Resolve 'messages' (or the legacy 'message_id'/'folder' pair) into
        a list of {"message_id", "folder"} dicts, dropping entries without a
        message_id."""

        raw = payload.get("messages")

        if raw is None:
            message_id = payload.get("message_id")
            if not message_id:
                return []
            raw = [
                {
                    "message_id": message_id,
                    "folder": payload.get("folder") or "INBOX",
                }
            ]
        elif isinstance(raw, dict):
            raw = [raw]

        normalized: list[dict[str, Any]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            message_id = entry.get("message_id")
            if not message_id:
                continue
            normalized.append(
                {
                    "message_id": message_id,
                    "folder": entry.get("folder") or "INBOX",
                }
            )

        return normalized
