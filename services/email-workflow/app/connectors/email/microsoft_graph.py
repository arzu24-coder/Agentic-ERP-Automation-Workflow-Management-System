from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin

import httpx


RETRYABLE_STATUS_CODES = {
    429,
    500,
    502,
    503,
    504,
}


class MicrosoftGraphError(RuntimeError):
    def __init__(
        self,
        status_code: int,
        message: str,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code


class MicrosoftGraphClient:
    """
    Small isolated Microsoft Graph HTTP client.

    Responsibilities:
    - authentication headers
    - HTTP calls
    - retries
    - Retry-After handling
    - JSON responses
    - streaming downloads

    Business logic does not belong here.
    """

    def __init__(
        self,
        base_url: str,
        access_token: str,
        timeout: float = 30.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.access_token = access_token
        self.timeout = timeout
        self.max_retries = max_retries
        self.http_client = http_client

    def _build_url(self, path_or_url: str) -> str:
        if path_or_url.startswith("https://"):
            return path_or_url

        return urljoin(
            self.base_url,
            path_or_url.lstrip("/"),
        )

    def _headers(
        self,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

        if extra_headers:
            headers.update(extra_headers)

        return headers

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> float:
        value = response.headers.get("Retry-After")

        if not value:
            return 0.0

        try:
            seconds = float(value)

            return max(0.0, min(seconds, 60.0))

        except ValueError:
            pass

        try:
            retry_at = parsedate_to_datetime(value)

            from datetime import datetime, timezone

            now = datetime.now(timezone.utc)

            seconds = (retry_at - now).total_seconds()

            return max(0.0, min(seconds, 60.0))

        except (TypeError, ValueError, OverflowError):
            return 0.0

    async def _sleep_before_retry(
        self,
        response: httpx.Response,
        attempt: int,
    ) -> None:
        retry_after = self._retry_after_seconds(response)

        if retry_after > 0:
            await asyncio.sleep(retry_after)
            return

        backoff = min(
            2 ** attempt,
            10,
        )

        await asyncio.sleep(backoff)

    async def request(
        self,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> httpx.Response:
        client = self.http_client

        owns_client = client is None

        if client is None:
            client = httpx.AsyncClient(
                timeout=self.timeout,
            )

        target_url = self._build_url(url)

        headers = self._headers(
            kwargs.pop("headers", None)
        )

        try:
            last_response: httpx.Response | None = None

            for attempt in range(self.max_retries + 1):
                try:
                    response = await client.request(
                        method,
                        target_url,
                        headers=headers,
                        **kwargs,
                    )

                except httpx.HTTPError as exc:
                    if attempt >= self.max_retries:
                        raise MicrosoftGraphError(
                            0,
                            "Microsoft Graph request failed",
                        ) from exc

                    await asyncio.sleep(
                        min(2 ** attempt, 10)
                    )

                    continue

                last_response = response

                if (
                    response.status_code
                    not in RETRYABLE_STATUS_CODES
                ):
                    break

                if attempt >= self.max_retries:
                    break

                await self._sleep_before_retry(
                    response,
                    attempt,
                )

            if last_response is None:
                raise MicrosoftGraphError(
                    0,
                    "Microsoft Graph did not return a response",
                )

            if last_response.status_code >= 400:
                raise MicrosoftGraphError(
                    last_response.status_code,
                    self._error_message(last_response),
                )

            return last_response

        finally:
            if owns_client:
                await client.aclose()

    @staticmethod
    def _error_message(
        response: httpx.Response,
    ) -> str:
        try:
            data = response.json()

            error = data.get("error", {})

            message = error.get("message")

            if message:
                return str(message)

        except (ValueError, TypeError):
            pass

        return "Microsoft Graph request failed"

    async def get_json(
        self,
        path_or_url: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        response = await self.request(
            "GET",
            path_or_url,
            **kwargs,
        )

        try:
            data = response.json()

        except ValueError as exc:
            raise MicrosoftGraphError(
                response.status_code,
                "Microsoft Graph returned invalid JSON",
            ) from exc

        if not isinstance(data, dict):
            raise MicrosoftGraphError(
                response.status_code,
                "Microsoft Graph returned an unexpected response",
            )

        return data

    async def stream(
        self,
        path_or_url: str,
    ) -> AsyncIterator[bytes]:
        """
        Stream binary content with retry support.

        Retries happen before yielding bytes, so callers never receive
        partial content from a failed attempt.
        """

        client = self.http_client

        owns_client = client is None

        if client is None:
            client = httpx.AsyncClient(
                timeout=self.timeout,
            )

        target_url = self._build_url(path_or_url)

        headers = self._headers(
            {
                "Accept": "*/*",
            }
        )

        try:
            for attempt in range(self.max_retries + 1):
                try:
                    async with client.stream(
                        "GET",
                        target_url,
                        headers=headers,
                    ) as response:
                        if (
                            response.status_code
                            in RETRYABLE_STATUS_CODES
                            and attempt < self.max_retries
                        ):
                            await self._sleep_before_retry(
                                response,
                                attempt,
                            )
                            continue

                        if response.status_code >= 400:
                            raise MicrosoftGraphError(
                                response.status_code,
                                self._error_message(response),
                            )

                        async for chunk in response.aiter_bytes(
                            chunk_size=1024 * 1024
                        ):
                            if chunk:
                                yield chunk

                        return

                except MicrosoftGraphError:
                    raise

                except httpx.HTTPError as exc:
                    if attempt >= self.max_retries:
                        raise MicrosoftGraphError(
                            0,
                            "Microsoft Graph download failed",
                        ) from exc

                    await asyncio.sleep(
                        min(2 ** attempt, 10)
                    )

        finally:
            if owns_client:
                await client.aclose()