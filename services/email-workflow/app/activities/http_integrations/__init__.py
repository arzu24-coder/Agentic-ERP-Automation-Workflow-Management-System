"""Protocol/vendor integrations used by the HTTP API Request activity.

The generic activity (``app/activities/http_request.py``) handles plain HTTP calls.
When a URL needs special handling (a protocol handshake, a vendor-specific flow, ...),
put that logic in its own module here, so the generic activity stays readable.

Each integration module exposes:

* ``matches(url, method, body) -> bool``: should this integration handle the request?
* ``async run(request: IntegrationRequest) -> IntegrationResult``: do the work.

``http_request.py`` checks the integrations in ``INTEGRATIONS`` order and uses the first match.

To add a new integration:
1. Create ``app/activities/http_integrations/<name>.py`` with ``matches`` and ``run``.
2. Add the module to ``INTEGRATIONS`` below.
3. Add tests (see the MCP tests in ``tests/test_http_auth.py``).
"""

from __future__ import annotations

from app.activities.http_integrations import mcp
from app.activities.http_integrations.base import IntegrationRequest, IntegrationResult

# Checked in order; the first module whose ``matches`` returns True handles the request.
INTEGRATIONS = (mcp,)


def find_integration(url: str, method: str, body: object):
    """Return the integration module that should handle this request, or None for a plain HTTP call."""
    for module in INTEGRATIONS:
        if module.matches(url, method, body):
            return module
    return None


__all__ = ["INTEGRATIONS", "IntegrationRequest", "IntegrationResult", "find_integration", "mcp"]
