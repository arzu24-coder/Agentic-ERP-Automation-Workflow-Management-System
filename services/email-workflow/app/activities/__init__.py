"""Activity adapter package for the dynamic workflow engine.

Each concrete activity implements :class:`BaseActivity` and is resolved at
runtime through the Activity Registry (``app/services/registry.py``) — the
graph executor never hardcodes ``if node_type == ...`` logic.
"""

from app.activities.base import BaseActivity, build_result

__all__ = ["BaseActivity", "build_result"]
