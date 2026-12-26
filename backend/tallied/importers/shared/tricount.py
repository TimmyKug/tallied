"""Tricount, read through a group's sharing link.

The app has no file export any more. Its own service answers anyone who has the link; Tallied
asks it the way the app does. That interface is unofficial and undocumented, so it may change
without notice: everything unexpected ends in a clear message instead of half an import.

The link also allows changing the group, so requests are allowlisted to the two that are
needed to read, and the link is not stored.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from tallied.importers.base import ImportErrorMessage
from tallied.importers.shared import (
    EXPENSE,
    INCOME,
    SETTLEMENT,
    SharedEntry,
    SharedFile,
    by_currency,
)

BASE = "https://api.tricount.bunq.com"
# The service answers only its own app, in a recent version: under Tallied's name it refuses to
# start a session, and an old version is told to update.
_APP = "com.bunq.tricount.android:RELEASE:14.10.1:4160:ANDROID:15:C"
_KEY = re.compile(r"[A-Za-z0-9_-]{6,64}")
_ALLOWED = (
    ("POST", re.compile(r"/v1/session-registry-installation")),
    ("GET", re.compile(r"/v1/user/\d+/registry")),
)
_KINDS = {"NORMAL": EXPENSE, "INCOME": INCOME, "BALANCE": SETTLEMENT}
_CHANGED = "Tricount answered in a way Tallied doesn't know; its service may have changed"


def link_key(link: str) -> str:
    """The group's key from https://tricount.com/tAbCdEf…, or the key by itself."""
    link = link.strip()
    if "/" in link:
        parts = urlsplit(link if "://" in link else f"https://{link}")
        if parts.hostname not in ("tricount.com", "www.tricount.com"):
            raise ImportErrorMessage("this is not a tricount.com link")
        link = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if not _KEY.fullmatch(link):
        raise ImportErrorMessage("this is not a Tricount sharing link")
    return link


def _request(client: httpx.Client, method: str, path: str, **kw: Any) -> list[dict[str, Any]]:
    if not any(method == m and p.fullmatch(path) for m, p in _ALLOWED):
        raise RuntimeError(f"refused: {method} {path} (Tallied only reads)")
    try:
        r = client.request(method, path, **kw)
    except httpx.HTTPError as e:
        raise ImportErrorMessage("Tricount can't be reached; try again later") from e
    if r.status_code in (403, 404):
        raise ImportErrorMessage("Tricount doesn't know this link, or it isn't shared any more")
    if r.status_code == 422 and "update your app" in r.text.lower():
        raise ImportErrorMessage(
            "Tricount wants a newer version of its app; Tallied needs an update"
        )
    if r.status_code != 200:
        raise ImportErrorMessage(f"Tricount refused the request (status {r.status_code})")
    try:
        items = r.json()["Response"]
    except (ValueError, KeyError, TypeError) as e:
        raise ImportErrorMessage(_CHANGED) from e
    if not isinstance(items, list):
        raise ImportErrorMessage(_CHANGED)
    return items


def _without_link(value: Any, key: str) -> Any:
    """The answer without the group's key wherever it may be repeated: entries are stored as
    they came, and whoever has the key can edit the group."""
    if isinstance(value, dict):
        return {k: _without_link(v, key) for k, v in value.items() if "token" not in k.lower()}
    if isinstance(value, list):
        return [_without_link(v, key) for v in value]
    return value.replace(key, "…") if isinstance(value, str) else value


def fetch_registry(link: str, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    key = link_key(link)
    device = str(uuid.uuid4())
    # The service wants a key per device. It is used for nothing else and thrown away.
    public = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    with httpx.Client(
        base_url=BASE,
        timeout=30,
        transport=transport,
        headers={
            "User-Agent": _APP,
            "app-id": device,
            "X-Bunq-Client-Request-Id": str(uuid.uuid4()),
        },
    ) as client:
        session: dict[str, Any] = {}
        for item in _request(
            client,
            "POST",
            "/v1/session-registry-installation",
            json={
                "app_installation_uuid": device,
                "client_public_key": public,
                "device_description": "Android",
            },
        ):
            session.update(item)
        try:
            token, user = session["Token"]["token"], int(session["UserPerson"]["id"])
        except (KeyError, TypeError, ValueError) as e:
            raise ImportErrorMessage(_CHANGED) from e
        found = _request(
            client,
            "GET",
            f"/v1/user/{user}/registry",
            params={"public_identifier_token": key},
            headers={"X-Bunq-Client-Authentication": token},
        )
    if not found:
        raise ImportErrorMessage("Tricount doesn't know this link, or it isn't shared any more")
    registry = found[0].get("Registry")
    if not isinstance(registry, dict):
        raise ImportErrorMessage(_CHANGED)
    return _without_link(registry, key)


def _member(wrapped: dict[str, Any]) -> tuple[str, str]:
    m = next(iter(wrapped.values()))
    return m["uuid"], m["alias"]["display_name"].strip()


def _category(name: str | None) -> str:
    return "" if name in (None, "UNCATEGORIZED") else name.replace("_", " ").capitalize()


def parse_registry(reg: dict[str, Any]) -> SharedFile:
    """The amounts are in the group's currency; what was paid in another is converted there."""
    try:
        members = dict(_member(m) for m in reg["memberships"])
        title = (reg.get("title") or "Tricount").strip()[:150]
        raw = [e["RegistryEntry"] for e in reg["all_registry_entry"]]
        key = str(reg.get("uuid") or reg["id"])
    except (KeyError, TypeError, AttributeError, StopIteration) as e:
        raise ImportErrorMessage(_CHANGED) from e
    names = list(members.values())
    if len(set(names)) < len(names):
        raise ImportErrorMessage("two people in this group have the same name")
    entries: list[SharedEntry] = []
    errors: list[str] = []
    for r in raw:
        try:
            if r.get("status", "ACTIVE") != "ACTIVE":
                continue
            kind = _KINDS[r["type_transaction"]]
            cost = abs(Decimal(r["amount"]["value"]))
            payer = members[_member(r["membership_owned"])[0]]
            shares: dict[str, Decimal] = {}
            for a in r["allocations"]:
                who = members[_member(a["membership"])[0]]
                shares[who] = shares.get(who, Decimal(0)) + abs(Decimal(a["amount"]["value"]))
            if sum(shares.values()) != cost:
                raise ValueError("the shares don't add up to the amount")
            sign = -1 if kind == INCOME else 1
            net = {p: -sign * v for p, v in shares.items()}
            net[payer] = net.get(payer, Decimal(0)) + sign * cost
            entries.append(
                SharedEntry(
                    ref=f"{r['id']}:{r.get('updated', '')}",
                    day=date.fromisoformat(r["date"][:10]),
                    title=(r.get("description") or "").strip(),
                    currency=r["amount"]["currency"],
                    cost=cost,
                    net={p: v for p, v in net.items() if v},
                    paid={payer: cost},
                    kind=kind,
                    category=_category(r.get("category")),
                    original=r,
                )
            )
        except (KeyError, TypeError, ValueError, InvalidOperation, StopIteration) as e:
            what = r.get("description") if isinstance(r, dict) else None
            errors.append(f"{what or 'an entry'}: could not be read ({e})")
    if raw and not entries and errors:
        raise ImportErrorMessage(_CHANGED)
    return SharedFile("tricount", title, names, by_currency(key, title, entries), errors)
