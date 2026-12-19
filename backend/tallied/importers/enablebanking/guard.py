"""Hard read-only guarantee for Enable Banking: refuse anything but allowlisted requests.

Enable Banking also offers payment initiation (``/payments``). An application registered
for account information can't use it anyway, but Tallied doesn't rely on that: every request
goes through :func:`check`, which only lets through the methods and paths below.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

HOST = "api.enablebanking.com"

_ID = r"[A-Za-z0-9._~-]{1,128}"

#: (method, path) pairs Tallied may send. Everything here reads, or sets up and ends the
#: read-only consent.
ALLOWED = (
    ("GET", re.compile(r"/application")),  # our app's own settings (redirect URLs)
    ("GET", re.compile(r"/aspsps")),  # the list of banks
    ("POST", re.compile(r"/auth")),  # start a consent for account information
    ("POST", re.compile(r"/sessions")),  # finish it with the code from the redirect
    ("GET", re.compile(rf"/sessions/{_ID}")),
    ("DELETE", re.compile(rf"/sessions/{_ID}")),  # end the consent (removing a connection)
    ("GET", re.compile(rf"/accounts/{_ID}/(details|balances|transactions)")),
)

#: Examples of what must never be sent (used by the tests).
FORBIDDEN_EXAMPLES = (
    ("POST", "/payments"),
    ("GET", "/payments/abc"),
    ("DELETE", "/payments/abc"),
    ("POST", "/payments/abc/transfers"),
    ("POST", "/accounts/abc/transactions"),
    ("PUT", "/sessions/abc"),
    ("GET", "/accounts/../payments"),
)


class ForbiddenRequestError(RuntimeError):
    """A request outside the read-only allowlist. Never sent."""


def check(method: str, url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != HOST or parts.port not in (None, 443):
        raise ForbiddenRequestError(f"refused: {method} {url} (not Enable Banking's API)")
    path = parts.path
    if ".." in path or "//" in path:
        raise ForbiddenRequestError(f"refused: {method} {path}")
    method = method.upper()
    for allowed_method, pattern in ALLOWED:
        if method == allowed_method and pattern.fullmatch(path):
            return
    raise ForbiddenRequestError(f"refused: {method} {path} (Tallied only reads)")
