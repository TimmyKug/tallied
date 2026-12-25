"""A small client for Enable Banking's API (account information only).

Every request is signed with a short-lived JWT made from the application's private key
(RS256, ``kid`` = application ID) and passes the read-only guard in its transport, so
nothing outside :data:`guard.ALLOWED` can leave the process.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import httpx

from tallied.importers.enablebanking import guard

log = logging.getLogger(__name__)

BASE_URL = f"https://{guard.HOST}"
#: Lifetime of each request's JWT (the API accepts up to 24 hours).
JWT_TTL = 600
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
#: Safety stop for paged transaction lists.
MAX_PAGES = 1000

#: Headers that tell the bank the account holder is present (then the bank's limit on
#: background fetches, often 4 a day, doesn't apply). Enable Banking wants either all the
#: bank's required ones or none.
PSU_HEADERS = (
    "Psu-Ip-Address",
    "Psu-User-Agent",
    "Psu-Referer",
    "Psu-Accept",
    "Psu-Accept-Charset",
    "Psu-Accept-Encoding",
    "Psu-Accept-Language",
)


class ApiError(RuntimeError):
    """An error answer from Enable Banking (``code`` as in its ErrorCode list)."""

    def __init__(self, status: int, code: str | None, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class _GuardedTransport(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport):
        self.inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        guard.check(request.method, str(request.url))
        return self.inner.handle_request(request)


def make_jwt(app_id: str, private_key: str, now: float | None = None) -> str:
    import jwt

    iat = int(now if now is not None else time.time())
    body = {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": iat,
        "exp": iat + JWT_TTL,
    }
    return jwt.encode(body, private_key, algorithm="RS256", headers={"kid": app_id})


def check_private_key(pem: str) -> None:
    """Raise ValueError unless ``pem`` is an RSA private key in PEM form."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        key = load_pem_private_key(pem.encode(), password=None)
    except Exception as e:
        raise ValueError(
            "That isn't a private key in PEM form (a .pem file starting with "
            "-----BEGIN PRIVATE KEY-----)."
        ) from e
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("Enable Banking uses RSA keys; this key is a different kind.")


class Client:
    def __init__(
        self, app_id: str, private_key: str, *, transport: httpx.BaseTransport | None = None
    ):
        self.app_id = app_id
        self.private_key = private_key
        self.complete = False  # whether the last `transactions` reached the last page
        self.http = httpx.Client(
            base_url=BASE_URL,
            timeout=TIMEOUT,
            transport=_GuardedTransport(transport or httpx.HTTPTransport(retries=2)),
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        psu: dict[str, str] | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {make_jwt(self.app_id, self.private_key)}"}
        headers.update(psu or {})
        r = self.http.request(
            method,
            path,
            params={k: v for k, v in (params or {}).items() if v is not None},
            json=json,
            headers=headers,
        )
        if r.status_code >= 400:
            code: str | None = None
            message = r.text[:300]
            try:
                body = r.json()
                raw = body.get("error") or body.get("code")
                code = raw if isinstance(raw, str) else None
                message = str(body.get("message") or body.get("detail") or message)
            except Exception:
                pass
            raise ApiError(r.status_code, code, message)
        return r.json() if r.content else {}

    # --- calls ----------------------------------------------------------------------------

    def application(self) -> dict[str, Any]:
        return self._request("GET", "/application")

    def aspsps(self, country: str | None = None) -> list[dict[str, Any]]:
        return self._request("GET", "/aspsps", params={"country": country}).get("aspsps", [])

    def start_auth(
        self,
        *,
        aspsp_name: str,
        aspsp_country: str,
        valid_until: datetime,
        state: str,
        redirect_url: str,
        psu_type: str = "personal",
        language: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "access": {"valid_until": valid_until.isoformat()},
            "aspsp": {"name": aspsp_name, "country": aspsp_country},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": psu_type,
        }
        if language:
            body["language"] = language
        return self._request("POST", "/auth", json=body)

    def create_session(self, code: str) -> dict[str, Any]:
        return self._request("POST", "/sessions", json={"code": code})

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self._request("GET", f"/sessions/{session_id}")

    def delete_session(self, session_id: str) -> None:
        self._request("DELETE", f"/sessions/{session_id}")

    def balances(self, uid: str, psu: dict[str, str] | None = None) -> list[dict[str, Any]]:
        return self._request("GET", f"/accounts/{uid}/balances", psu=psu).get("balances", [])

    def transactions(
        self,
        uid: str,
        *,
        date_from: date | None = None,
        strategy: str | None = None,
        psu: dict[str, str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """All transactions since ``date_from``, following continuation keys. ``complete`` then
        tells whether that reached the last page."""
        params: dict[str, Any] = {
            "date_from": date_from.isoformat() if date_from else None,
            "strategy": strategy,
        }
        seen: set[str] = set()
        self.complete = False
        for _ in range(MAX_PAGES):
            page = self._request("GET", f"/accounts/{uid}/transactions", params=params, psu=psu)
            yield from page.get("transactions") or []
            key = page.get("continuation_key")
            if not key:
                self.complete = True
                return
            if key in seen:
                break
            seen.add(key)
            params = {**params, "continuation_key": key}
        log.warning("stopped after %s pages of transactions", len(seen))
