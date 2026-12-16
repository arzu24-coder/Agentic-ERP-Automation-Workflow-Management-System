"""Browser automation workflow activities."""

from app.activities.browser_activities.browser_open import (
    BrowserOpenActivity,
)

from app.activities.browser_activities.browser_navigate import BrowserNavigateActivity
from app.activities.browser_activities.browser_find_element import BrowserFindElementActivity
from app.activities.browser_activities.browser_click import BrowserClickActivity
from app.activities.browser_activities.browser_type import BrowserTypeActivity

__all__ = [
    "BrowserOpenActivity",
    "BrowserNavigateActivity",
    "BrowserFindElementActivity",
    "BrowserClickActivity",
    "BrowserTypeActivity",
]