"""Browser automation infrastructure."""

from app.services.browser.manager import (
    BrowserSession,
    BrowserSessionManager,
    browser_session_manager,
)

__all__ = [
    "BrowserSession",
    "BrowserSessionManager",
    "browser_session_manager",
]