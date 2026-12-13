"""Hard read-only guarantee for Trade Republic: refuse anything but allowlisted requests.

pytr can do much more than read: place and cancel orders, change savings plans, pay money
out. Tallied talks to Trade Republic only through :class:`ReadOnlyApi`, which

- sends a websocket subscription only if its type is in :data:`ALLOWED_SUBSCRIPTIONS`
  (every order, savings plan and alarm action is a subscription too, so this is the gate);
- sends an HTTP request only if its method and path are in :data:`ALLOWED_HTTP` (login,
  session refresh, account settings);
- refuses pytr's methods that send HTTP requests around the session (payout, cost queries).
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

#: Websocket subscription types Tallied may send. Everything here only reads data.
ALLOWED_SUBSCRIPTIONS = frozenset(
    {
        "timelineTransactions",  # the account's bookings, page by page
        "timelineActivityLog",  # other timeline events (documents, corporate actions)
        "timelineDetailV2",  # one event's details: shares, price, fees, taxes
        "compactPortfolioByType",  # depot positions
        "cash",  # cash balance
        "instrument",  # a security's name and exchanges
        "ticker",  # a security's current price
    }
)

#: Examples of what must never be sent (used by the tests).
FORBIDDEN_EXAMPLES = (
    "simpleCreateOrder",
    "cancelOrder",
    "createSavingsPlan",
    "changeSavingsPlan",
    "cancelSavingsPlan",
    "createPriceAlarm",
    "cancelPriceAlarm",
    "addToWatchlist",
    "removeFromWatchlist",
    "subscribeNews",
)

#: HTTP requests Tallied may send: (method, path pattern on api.traderepublic.com).
ALLOWED_HTTP = (
    ("POST", re.compile(r"/api/v2/auth/web/login")),
    ("GET", re.compile(r"/api/v2/auth/web/login/processes/[\w-]+")),
    ("POST", re.compile(r"/api/v2/auth/web/login/processes/[\w-]+/authenticator-verification")),
    ("GET", re.compile(r"/api/v1/auth/web/session")),
    ("GET", re.compile(r"/api/v2/auth/account")),
)

_HOST = "api.traderepublic.com"


class ForbiddenRequestError(RuntimeError):
    """Raised instead of sending a request that isn't read-only."""


def check_subscription(payload: dict[str, Any]) -> None:
    kind = str(payload.get("type", ""))
    if kind not in ALLOWED_SUBSCRIPTIONS:
        raise ForbiddenRequestError(
            f"Tallied is read-only: refusing to send Trade Republic request {kind!r}"
        )


def check_http(method: str, url: str) -> None:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    method = method.upper()
    if parts.scheme == "https" and parts.hostname == _HOST and not parts.query:
        for allowed, pattern in ALLOWED_HTTP:
            if method == allowed and pattern.fullmatch(parts.path):
                return
    raise ForbiddenRequestError(
        f"Tallied is read-only: refusing to send {method} {parts.hostname}{parts.path}"
    )


def _guarded_session() -> Any:
    import requests

    class GuardedSession(requests.Session):
        def request(self, method, url, *args, **kwargs):  # type: ignore[override]
            check_http(str(method), str(url))
            return super().request(method, url, *args, **kwargs)

    return GuardedSession()


def _refuse(*_args: Any, **_kwargs: Any) -> Any:
    raise ForbiddenRequestError("Tallied is read-only: this Trade Republic call is disabled")


def make_api(phone: str, pin: str, locale: str = "de") -> Any:
    """A pytr client for this login that can only read. Needs the ``traderepublic`` extra."""
    from pytr.api import TradeRepublicApi

    class ReadOnlyApi(TradeRepublicApi):
        # Money and cost endpoints bypass the session in pytr: never reachable from Tallied.
        payout = confirm_payout = order_cost = savings_plan_cost = _refuse

        def __init__(self) -> None:
            # The v2 web login needs no browser-made WAF token; it asks for confirmation in the
            # Trade Republic app (or an authenticator code) and keeps the phone logged in.
            super().__init__(
                phone_no=phone, pin=pin, locale=locale, use_v2_login=True, waf_token=""
            )
            # pytr keeps these on the class; give every client its own.
            self.subscriptions = {}
            self._previous_responses = {}
            self._lock = asyncio.Lock()
            self._ws = None
            self._subscription_id_counter = 1
            session = _guarded_session()
            session.headers = self._default_headers
            self._websession = session

        async def subscribe(self, payload):  # type: ignore[override]
            check_subscription(payload)
            return await super().subscribe(payload)

    return ReadOnlyApi()
