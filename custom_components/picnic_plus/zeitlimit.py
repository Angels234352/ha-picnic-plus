"""Default timeout for the Picnic API session.

The Picnic library sends its requests without a timeout, so a dead connection
could block an executor thread indefinitely.
"""

from __future__ import annotations

from typing import Any

from requests.adapters import HTTPAdapter

# (connect, read) in seconds
API_TIMEOUT = (10, 30)


class TimeoutAdapter(HTTPAdapter):
    """Applies ``API_TIMEOUT`` to requests that do not set their own timeout."""

    def send(self, request, stream=False, timeout=None, **kwargs: Any):
        if timeout is None:
            timeout = API_TIMEOUT
        return super().send(request, stream=stream, timeout=timeout, **kwargs)


def ensure_timeout(client: Any) -> None:
    """Give the client's session a default timeout (safe to call repeatedly)."""
    session = getattr(client, "session", None)
    if session is None or not hasattr(session, "mount"):
        return
    if not isinstance(session.get_adapter("https://"), TimeoutAdapter):
        session.mount("https://", TimeoutAdapter())
