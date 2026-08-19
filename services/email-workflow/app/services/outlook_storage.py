from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_INVALID_FILENAME = re.compile(
    r"[^A-Za-z0-9._-]+"
)


def sanitize_filename(
    filename: str,
) -> str:
    """
    Safely convert an untrusted attachment filename
    into a local filename.
    """

    filename = filename or "attachment"

    name = Path(
        filename.replace("\\", "/")
    ).name

    name = _INVALID_FILENAME.sub(
        "_",
        name,
    )

    name = name.strip("._")

    return name or "attachment"


class OutlookAttachmentStorage:
    """
    Local filesystem storage for Outlook attachments.
    """

    def __init__(
        self,
        root: str,
    ) -> None:
        self.root = Path(root)

    def path_for(
        self,
        filename: str,
        message_id: str,
        attachment_id: str,
        received_at: datetime | None = None,
    ) -> Path:
        timestamp = (
            received_at
            or datetime.now()
        )

        safe_filename = sanitize_filename(
            filename
        )

        safe_message_id = self._safe_identifier(
            message_id
        )

        safe_attachment_id = self._safe_identifier(
            attachment_id
        )

        return (
            self.root
            / f"{timestamp.year:04d}"
            / f"{timestamp.month:02d}"
            / safe_message_id
            / f"{safe_attachment_id}_{safe_filename}"
        )

    @staticmethod
    def _safe_identifier(
        value: str,
    ) -> str:
        value = str(value or "unknown")

        value = re.sub(
            r"[^A-Za-z0-9_-]+",
            "_",
            value,
        )

        return value[:150] or "unknown"

    async def save_stream(
        self,
        chunks,
        destination: Path,
        max_size_bytes: int,
    ) -> int:
        """
        Save a streamed attachment atomically.

        Returns the number of bytes written.
        """

        temporary = destination.with_name(
            f".{destination.name}.part"
        )

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        bytes_written = 0

        try:
            with temporary.open(
                "wb"
            ) as output:

                async for chunk in chunks:
                    if not chunk:
                        continue

                    bytes_written += len(chunk)

                    if (
                        bytes_written
                        > max_size_bytes
                    ):
                        raise ValueError(
                            "Attachment exceeds configured "
                            "maximum size"
                        )

                    output.write(chunk)

            temporary.replace(
                destination
            )

            return bytes_written

        except Exception:
            temporary.unlink(
                missing_ok=True
            )

            raise