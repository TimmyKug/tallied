"""Who is the assistant? Its client ID is an HTTPS URL of a JSON document that describes it
(OAuth Client ID Metadata Document).

Fetching a URL somebody else chose is the risky part, so: only for a signed-in user, HTTPS on
the standard port, public addresses only, connected to the very address that was checked, no
redirects, a small size limit and a deadline.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

MAX_BYTES = 20_000
DEADLINE = 8.0
CACHE_SECONDS = 600
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


class ClientError(ValueError):
    """The assistant can't be accepted; the message is shown to the user."""


@dataclass(frozen=True)
class Client:
    id: str
    name: str
    redirect_uris: tuple[str, ...]

    @property
    def host(self) -> str:
        return urlsplit(self.id).hostname or ""


_cache: dict[str, tuple[float, Client]] = {}


def is_loopback(uri: str) -> bool:
    return (urlsplit(uri).hostname or "") in LOOPBACK


def _check_id(client_id: str) -> str:
    """The host of a well-formed client ID."""
    bad = ClientError("this assistant doesn't identify itself in a way Tallied supports")
    if len(client_id) > 500 or not client_id.isascii() or not client_id.isprintable():
        raise bad
    try:
        url = urlsplit(client_id)
        port = url.port
    except ValueError:
        raise bad from None
    if (
        url.scheme != "https"
        or not url.hostname
        or url.path in ("", "/")
        or port not in (None, 443)
        or "@" in url.netloc
        or "#" in client_id
        or " " in client_id
        or "\\" in client_id
        or any(part in (".", "..") for part in url.path.split("/"))
    ):
        raise bad
    return url.hostname


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        # IPv6 forms that carry an IPv4 address inside could lead back into a private network.
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo:
            return False
        if ip not in ipaddress.ip_network("2000::/3"):
            return False
    return ip.is_global and not ip.is_multicast


def _resolve(host: str) -> str:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise ClientError(f"{host} can't be found") from None
    addresses = [str(info[4][0]) for info in infos]
    if not addresses or not all(is_public(a) for a in addresses):
        raise ClientError(f"{host} isn't a public address")
    # Prefer IPv4: many home servers have no IPv6 route.
    return next((a for a in addresses if ":" not in a), addresses[0])


def _download(client_id: str, host: str, address: str) -> bytes:
    """GET from exactly `address`; the certificate must still be valid for `host`."""
    url = httpx.URL(client_id).copy_with(host=address)
    failed = ClientError(f"couldn't read the assistant's description from {host}")
    end = time.monotonic() + DEADLINE
    body = b""
    try:
        with (
            httpx.Client(timeout=4, follow_redirects=False, trust_env=False) as http,
            http.stream(
                "GET",
                url,
                headers={
                    "Host": host,
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "User-Agent": "Tallied",
                },
                extensions={"sni_hostname": host},
            ) as r,
        ):
            if r.status_code != 200:
                raise failed
            for chunk in r.iter_raw(4096):
                body += chunk
                if len(body) > MAX_BYTES or time.monotonic() > end:
                    raise failed
    except httpx.HTTPError:
        raise failed from None
    return body


def _clean_name(name: str) -> str:
    """The name is the assistant's own claim: no control or direction-changing characters."""
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C")
    return " ".join(name.split())[:60]


def _valid_redirect(uri: object) -> bool:
    if not isinstance(uri, str) or len(uri) > 1000 or not uri.isascii() or not uri.isprintable():
        return False
    try:
        url = urlsplit(uri)
        _ = url.port
    except ValueError:
        return False
    if not url.hostname or "@" in url.netloc or "#" in uri or "\\" in uri or " " in uri:
        return False
    return url.scheme == "https" or (url.scheme == "http" and url.hostname in LOOPBACK)


def parse(client_id: str, body: bytes) -> Client:
    host = _check_id(client_id)
    invalid = ClientError(f"the assistant's description at {host} isn't valid")
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError):
        raise invalid from None
    if not isinstance(doc, dict) or doc.get("client_id") != client_id:
        raise invalid
    # We only do public clients (PKCE). One that expects its key to be checked must not be
    # let in without that check.
    if doc.get("token_endpoint_auth_method", "none") != "none":
        raise ClientError(f"{host} needs a kind of login that Tallied doesn't support")
    uris = doc.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(_valid_redirect(u) for u in uris):
        raise invalid
    name = doc.get("client_name")
    return Client(
        id=client_id,
        name=(_clean_name(name) if isinstance(name, str) else "") or host,
        redirect_uris=tuple(uris),
    )


def fetch(client_id: str) -> Client:
    now = time.monotonic()
    hit = _cache.get(client_id)
    if hit and hit[0] > now:
        return hit[1]
    host = _check_id(client_id)
    client = parse(client_id, _download(client_id, host, _resolve(host)))
    if len(_cache) >= 100:
        _cache.clear()
    _cache[client_id] = (now + CACHE_SECONDS, client)
    return client


def redirect_allowed(client: Client, uri: str) -> bool:
    """Exact match; on the user's own computer the port may differ (RFC 8252 §7.3)."""
    if not _valid_redirect(uri):
        return False
    if uri in client.redirect_uris:
        return True

    def without_port(u: str) -> tuple[str, str | None, str, str]:
        p = urlsplit(u)
        return p.scheme, p.hostname, p.path, p.query

    return is_loopback(uri) and any(
        is_loopback(u) and without_port(u) == without_port(uri) for u in client.redirect_uris
    )
