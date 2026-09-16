"""In-process Playwright browser session management.

Browser activities are intentionally kept behind this small abstraction. The
activity layer deals with session IDs, while this module owns the live
Playwright objects (Playwright -> Browser -> BrowserContext -> Page).

This first implementation keeps sessions in the Temporal worker process. That
is enough to establish the browser-open contract and allows the next browser
activities (navigate/click/type/close) to reuse the same session manager.

A future dedicated browser service can replace this implementation without
changing the activity contract.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)


SUPPORTED_BROWSERS = {
    "chromium",
    "firefox",
    "webkit",
}


@dataclass(slots=True)
class BrowserSession:
    """Live browser resources associated with one workflow session."""

    session_id: str
    execution_id: int | str | None
    browser_name: str
    headless: bool
    timeout_ms: int
    browser: Browser
    context: BrowserContext
    page: Page


class BrowserSessionManager:
    """Own live Playwright sessions for browser workflow activities."""

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = asyncio.Lock()

    async def _ensure_playwright(self) -> Playwright:
        if self._playwright is None:
            self._playwright = await async_playwright().start()

        return self._playwright

    async def create_session(
        self,
        *,
        execution_id: int | str | None,
        browser_name: str = "chromium",
        headless: bool = True,
        viewport_width: int = 1280,
        viewport_height: int = 720,
        timeout_ms: int = 30_000,
    ) -> BrowserSession:
        """Launch a browser and create its first page."""

        browser_name = browser_name.strip().lower()

        if browser_name not in SUPPORTED_BROWSERS:
            raise ValueError(
                f"Unsupported browser '{browser_name}'. "
                f"Supported browsers: "
                f"{', '.join(sorted(SUPPORTED_BROWSERS))}"
            )

        if viewport_width < 320 or viewport_width > 7680:
            raise ValueError(
                "viewport_width must be between 320 and 7680"
            )

        if viewport_height < 240 or viewport_height > 4320:
            raise ValueError(
                "viewport_height must be between 240 and 4320"
            )

        if timeout_ms < 1_000 or timeout_ms > 300_000:
            raise ValueError(
                "timeout must be between 1000 and 300000 milliseconds"
            )

        async with self._lock:
            playwright = await self._ensure_playwright()

            browser_type = getattr(
                playwright,
                browser_name,
            )

            browser = await browser_type.launch(
                headless=headless
            )

            try:
                context = await browser.new_context(
                    viewport={
                        "width": viewport_width,
                        "height": viewport_height,
                    }
                )

                try:
                    page = await context.new_page()

                except Exception:
                    await context.close()
                    raise

            except Exception:
                await browser.close()
                raise

            page.set_default_timeout(
                timeout_ms
            )

            page.set_default_navigation_timeout(
                timeout_ms
            )

            session = BrowserSession(
                session_id=f"browser_{uuid.uuid4().hex}",
                execution_id=execution_id,
                browser_name=browser_name,
                headless=headless,
                timeout_ms=timeout_ms,
                browser=browser,
                context=context,
                page=page,
            )

            self._sessions[
                session.session_id
            ] = session

            return session

    def get_session(
        self,
        session_id: str,
        *,
        execution_id: int | str | None = None,
    ) -> BrowserSession:
        """Return a live session and optionally enforce execution ownership."""

        if not session_id:
            raise ValueError(
                "session_id is required"
            )

        session = self._sessions.get(
            session_id
        )

        if session is None:
            raise KeyError(
                f"Browser session '{session_id}' "
                "was not found"
            )

        if (
            execution_id is not None
            and str(session.execution_id)
            != str(execution_id)
        ):
            raise PermissionError(
                "Browser session does not belong "
                "to this execution"
            )

        return session

    async def close_session(
        self,
        session_id: str,
        *,
        execution_id: int | str | None = None,
    ) -> None:
        """Close one browser session."""

        async with self._lock:
            session = self.get_session(
                session_id,
                execution_id=execution_id,
            )

            self._sessions.pop(
                session_id,
                None,
            )

            try:
                await session.context.close()

            finally:
                await session.browser.close()

    async def close_all(self) -> None:
        """Best-effort cleanup for worker shutdown/tests."""

        async with self._lock:
            sessions = list(
                self._sessions.values()
            )

            self._sessions.clear()

            for session in sessions:

                try:
                    await session.context.close()

                except Exception:
                    pass

                try:
                    await session.browser.close()

                except Exception:
                    pass

            if self._playwright is not None:

                try:
                    await self._playwright.stop()

                finally:
                    self._playwright = None

    def session_count(self) -> int:
        """Return number of currently live sessions."""

        return len(self._sessions)


browser_session_manager = (
    BrowserSessionManager()
)