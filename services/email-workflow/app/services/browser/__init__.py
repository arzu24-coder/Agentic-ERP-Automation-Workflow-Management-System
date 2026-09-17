"""Browser automation infrastructure."""

from app.services.browser.manager import (
    BrowserSession,
    BrowserSessionManager,
    browser_session_manager,
)

from app.services.browser.selector import ( 
    SUPPORTED_STRATEGIES, 
    get_locator_metadata, 
    is_enabled, 
    is_visible, 
    resolve_locator, 
    validate_target, 
)

__all__ = [
    "BrowserSession",
    "BrowserSessionManager",
    "browser_session_manager",
    "SUPPORTED_STRATEGIES", 
    "get_locator_metadata", 
    "is_enabled", 
    "is_visible", 
    "resolve_locator", 
    "validate_target",
]