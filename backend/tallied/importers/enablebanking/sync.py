"""Enable Banking synchronisation: consent through the bank's own page, then read-only syncs.

The flow:

1. An admin enters the Enable Banking application (its ID and private key) once; the key is
   stored encrypted like bank PINs. The user registers Tallied's callback URL
   (:func:`redirect_url`) with that application.
2. Connecting a bank (:func:`start_auth`) asks Enable Banking for a consent link; the user
   approves access on the bank's page and is sent back to the callback, which turns the code
   into a session (:func:`finish_auth`). The consent lasts as long as the bank allows (often
   90 or 180 days); Tallied reminds the user before it ends.
3. Syncs (:func:`sync_connection`) read each account's transactions since the last success
   (with a few days of overlap; the first time as far back as the bank goes) and its balance.
   On a new account the opening balance is set so Tallied's balance matches the bank's.

User-started syncs send the user's own browser headers (PSU headers), so the bank's limit on
unattended fetches doesn't apply to them; the worker's syncs send none and run less often.

Everything here is read-only; see :mod:`tallied.importers.enablebanking.guard`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tallied.config import get_settings
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Account,
    AccountRole,
    AccountType,
    AppSetting,
    OpenBankingConnection,
    Transaction,
)
from tallied.domain import currencies, ledger
from tallied.domain.currency_codes import stated
from tallied.importers import unlisted
from tallied.importers.base import Entry
from tallied.importers.enablebanking.client import ApiError, Client, check_private_key
from tallied.importers.pipeline import ImportStats, import_entries
from tallied.notify.events import emit
from tallied.security import SecretBox

log = logging.getLogger(__name__)

APP_KEY = "enablebanking_app"
CALLBACK_PATH = "/api/open-banking/callback"
#: Where the callback sends the browser when the approval started in the phone app (its
#: in-app browser closes on this URL and the app continues).
APP_RETURN_URL = "tallied://settings/banks"
#: Marks a state made for the app. Part of the state, so it's covered by its hash.
_APP_SUFFIX = ".app"
#: Overlap with the previous sync, to catch late bookings with an older booking date.
OVERLAP_DAYS = 10
#: Consent length when the bank doesn't say (PSD2's usual 90 days).
DEFAULT_CONSENT = timedelta(days=90)
#: Never ask for more than this (PSD2 allows 180 days since 2023).
MAX_CONSENT = timedelta(days=180)
#: How long the user has to approve on the bank's page.
AUTH_TTL = timedelta(minutes=30)
ASPSP_CACHE_TTL = 12 * 3600

#: Tests replace this to talk to a fake Enable Banking.
client_factory: Callable[[str, str], Client] = Client


class OpenBankingError(RuntimeError):
    """A user-presentable problem."""


class OpenBankingUnavailable(OpenBankingError):
    pass


@dataclass
class SyncResult:
    connection_id: int
    accounts: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "connection_id": self.connection_id,
            "accounts": self.accounts,
            "stats": self.stats,
        }


# --- the application (instance-wide) ----------------------------------------------------------


def _box() -> SecretBox:
    key = get_settings().secret_key
    if not key:
        raise OpenBankingUnavailable(
            "TALLIED_SECRET_KEY is not set, so bank credentials can't be stored. "
            "Generate one with `tallied gen-key`."
        )
    return SecretBox(key)


def libraries_present() -> bool:
    try:
        import cryptography  # noqa: F401
        import jwt  # noqa: F401
    except ImportError:
        return False
    return True


def app_credentials(db: Session) -> tuple[str, str] | None:
    """(application ID, private key PEM), or None when not set up."""
    row = db.get(AppSetting, APP_KEY)
    if row is None or not row.secret or not get_settings().secret_key:
        return None
    try:
        data = json.loads(_box().decrypt(row.secret))
    except Exception:  # secret key changed: the stored value is unusable
        log.warning("stored Enable Banking application can't be decrypted (secret key changed?)")
        return None
    return data["app_id"], data["private_key"]


def available(db: Session) -> bool:
    return libraries_present() and app_credentials(db) is not None


def _normalize_app_id(app_id: str) -> str:
    import uuid

    try:
        return str(uuid.UUID(app_id.strip()))
    except ValueError as e:
        raise OpenBankingError(
            "That isn't an Enable Banking application ID (a UUID like "
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee; the key file is named after it)."
        ) from e


def set_app(db: Session, app_id: str | None, private_key: str | None, user_id: int | None) -> None:
    """Save the application (both values), or with ``app_id=None`` remove it."""
    row = db.get(AppSetting, APP_KEY)
    if app_id is None:
        if row is not None:
            db.delete(row)
        db.flush()
        return
    app_id = _normalize_app_id(app_id)
    if not private_key:
        current = app_credentials(db)
        if current is None:
            raise OpenBankingError("Choose the application's private key file (.pem).")
        private_key = current[1]
    private_key = private_key.strip() + "\n"
    try:
        check_private_key(private_key)
    except ValueError as e:
        raise OpenBankingError(str(e)) from e
    if row is None:
        row = AppSetting(key=APP_KEY)
        db.add(row)
    row.secret = _box().encrypt(json.dumps({"app_id": app_id, "private_key": private_key}).encode())
    row.updated_by = user_id
    db.flush()


def redirect_url() -> str:
    return get_settings().base_url.rstrip("/") + CALLBACK_PATH


def make_client(db: Session) -> Client:
    if not libraries_present():
        raise OpenBankingUnavailable(
            "This server lacks the libraries for Enable Banking (PyJWT with cryptography)."
        )
    creds = app_credentials(db)
    if creds is None:
        raise OpenBankingUnavailable(
            "Enable Banking isn't set up: an admin enters the application in Settings → Banks. "
            "See docs/openbanking.md."
        )
    return client_factory(*creds)


def app_status(db: Session) -> dict[str, Any]:
    """What the settings page shows: set or not, the app's state at Enable Banking, and
    whether Tallied's callback URL is registered."""
    creds = app_credentials(db)
    out: dict[str, Any] = {
        "set": creds is not None,
        "app_id": creds[0] if creds else None,
        "redirect_url": redirect_url(),
        "libraries": libraries_present(),
    }
    if creds is None or not libraries_present():
        return out
    try:
        with make_client(db) as client:
            info = client.application()
    except Exception as e:
        out["error"] = _explain(e)
        return out
    urls = info.get("redirect_urls") or []
    out.update(
        name=info.get("name"),
        environment=info.get("environment"),
        active=info.get("active"),
        redirect_registered=redirect_url() in urls,
    )
    return out


# --- banks --------------------------------------------------------------------------------------

_aspsp_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.Lock()


def list_aspsps(db: Session, country: str) -> list[dict[str, Any]]:
    """The banks Enable Banking reaches in a country (cached for a few hours)."""
    country = country.upper()
    with _cache_lock:
        hit = _aspsp_cache.get(country)
    if hit and time.monotonic() - hit[0] < ASPSP_CACHE_TTL:
        return hit[1]
    with make_client(db) as client:
        try:
            raw = client.aspsps(country)
        except Exception as e:
            raise OpenBankingError(_explain(e)) from e
    with _cache_lock:
        _aspsp_cache[country] = (time.monotonic(), raw)
    return raw


def _aspsp(db: Session, name: str, country: str) -> dict[str, Any] | None:
    try:
        banks = list_aspsps(db, country)
    except OpenBankingError:
        return None
    return next((a for a in banks if a.get("name") == name), None)


def bank_summary(a: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": a.get("name"),
        "country": a.get("country"),
        "logo": a.get("logo"),
        "bic": a.get("bic"),
        "beta": bool(a.get("beta")),
        "psu_types": a.get("psu_types") or ["personal"],
        "maximum_consent_validity": a.get("maximum_consent_validity"),
    }


# --- consent ------------------------------------------------------------------------------------


def _state_hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _consent_length(aspsp: Mapping[str, Any] | None) -> timedelta:
    seconds = (aspsp or {}).get("maximum_consent_validity")
    try:
        length = timedelta(seconds=int(seconds)) if seconds else DEFAULT_CONSENT
    except (TypeError, ValueError):
        length = DEFAULT_CONSENT
    return min(length, MAX_CONSENT) - timedelta(minutes=5)


def start_auth(
    db: Session, conn: OpenBankingConnection, language: str | None = None, *, app: bool = False
) -> str:
    """Ask for a consent link; the caller sends the user's browser there. With ``app``, the
    callback returns to the phone app instead of the web app."""
    aspsp = _aspsp(db, conn.aspsp_name, conn.aspsp_country)
    state = secrets.token_urlsafe(24) + (_APP_SUFFIX if app else "")
    with make_client(db) as client:
        try:
            r = client.start_auth(
                aspsp_name=conn.aspsp_name,
                aspsp_country=conn.aspsp_country,
                valid_until=datetime.now(UTC) + _consent_length(aspsp),
                state=state,
                redirect_url=redirect_url(),
                psu_type=conn.psu_type,
                language=language,
            )
        except Exception as e:
            raise OpenBankingError(_explain(e)) from e
    conn.auth_state = _state_hash(state)
    conn.auth_started_at = datetime.now(UTC)
    db.flush()
    return str(r["url"])


def return_url(state: str) -> str:
    """Where the callback sends the browser: the app (for its approvals) or the web app."""
    if state.endswith(_APP_SUFFIX):
        return APP_RETURN_URL
    return get_settings().base_url.rstrip("/") + "/settings/banks"


def connection_for_state(db: Session, state: str) -> OpenBankingConnection | None:
    if not state:
        return None
    return db.scalar(
        select(OpenBankingConnection).where(OpenBankingConnection.auth_state == _state_hash(state))
    )


def finish_auth(
    db: Session, conn: OpenBankingConnection, code: str | None, error: str | None = None
) -> None:
    """Turn the code from the bank's redirect into a session (or record why there's none)."""
    started = conn.auth_started_at
    conn.auth_state = None
    conn.auth_started_at = None
    if error or not code:
        conn.status_message = (
            "The bank didn't grant access"
            + (f" ({error})" if error else "")
            + ". Connect again to retry."
        )
        if conn.status == "new" or not conn.session_state:
            conn.status = "error"
        db.flush()
        raise OpenBankingError(conn.status_message)
    if started is None or datetime.now(UTC) - started > AUTH_TTL:
        conn.status_message = "The approval took too long. Connect again."
        db.flush()
        raise OpenBankingError(conn.status_message)
    old = _session_id(conn)
    with make_client(db) as client:
        try:
            s = client.create_session(code)
        except Exception as e:
            conn.status_message = _explain(e)
            db.flush()
            raise OpenBankingError(conn.status_message) from e
        if old and old != s.get("session_id"):
            try:
                client.delete_session(old)
            except Exception as e:  # the old consent ends on its own anyway
                log.info("couldn't end the previous session: %s", e)
    conn.session_state = _box().encrypt(str(s["session_id"]).encode())
    conn.session_accounts = [_account_info(a) for a in s.get("accounts") or []]
    until = (s.get("access") or {}).get("valid_until")
    conn.valid_until = _parse_datetime(until) if until else None
    if not conn.session_accounts:
        raise OpenBankingError(_no_accounts(db, conn))
    if not _readable(conn):
        raise OpenBankingError(_unreadable(db, conn))
    conn.status = "ok" if conn.last_success_at else "new"
    conn.status_message = None
    db.flush()


def _no_accounts(db: Session, conn: OpenBankingConnection) -> str:
    """The approval worked but covers no account: Enable Banking strips accounts that aren't
    linked to a restricted application, without an error. Linking them later doesn't change
    this session, so end it; the user then approves again."""
    end_session(db, conn)
    conn.valid_until = None
    conn.status = "error"
    message = (
        f"Connected, but Enable Banking shared no accounts from {conn.aspsp_name}. Most likely "
        "they aren't linked to your application yet: link them in Enable Banking's control "
        "panel (enablebanking.com), then approve again here."
    )
    conn.status_message = message
    db.flush()
    return message


def _readable(conn: OpenBankingConnection) -> bool:
    """Enable Banking leaves out the uid of accounts whose data it can't fetch."""
    return any(a.get("uid") for a in conn.session_accounts or [])


def _unreadable(db: Session, conn: OpenBankingConnection) -> str:
    message = (
        f"Enable Banking found your account at {conn.aspsp_name} but can't read its "
        "transactions or balance."
    )
    conn.status = "error"
    conn.status_message = message
    db.flush()
    return message


def _account_info(a: Mapping[str, Any]) -> dict[str, Any]:
    ids = a.get("account_id") or {}
    return {
        "uid": a.get("uid"),
        "hash": a.get("identification_hash"),
        "iban": ledger.normalize_iban(ids.get("iban")),
        "name": a.get("name") or a.get("product") or a.get("details"),
        "currency": (a.get("currency") or "")[:3],
        "type": a.get("cash_account_type"),
        "bic": (a.get("account_servicer") or {}).get("bic_fi"),
    }


def _parse_datetime(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _session_id(conn: OpenBankingConnection) -> str | None:
    if not conn.session_state:
        return None
    try:
        return _box().decrypt(conn.session_state).decode()
    except ValueError:
        return None


def end_session(db: Session, conn: OpenBankingConnection) -> None:
    """End the consent at the bank (best effort), e.g. when the connection is removed."""
    sid = _session_id(conn)
    conn.session_state = None
    if not sid or not available(db):
        return
    try:
        with make_client(db) as client:
            client.delete_session(sid)
    except Exception as e:
        log.info("couldn't end session of connection %s: %s", conn.id, e)


# --- PSU headers ------------------------------------------------------------------------------


def psu_headers(
    request_headers: Mapping[str, str], client_ip: str | None, required: Iterable[str] | None
) -> dict[str, str]:
    """Headers telling the bank the user is present, from the user's own request.

    Enable Banking wants all the headers the bank requires or none: if one can't be given,
    none are sent (the fetch then counts as unattended).
    """
    forwarded = (request_headers.get("x-forwarded-for") or "").split(",")[0].strip()
    have = {
        "psu-ip-address": forwarded or client_ip or "",
        "psu-user-agent": request_headers.get("user-agent", ""),
        "psu-referer": request_headers.get("referer", ""),
        "psu-accept": request_headers.get("accept", ""),
        "psu-accept-charset": request_headers.get("accept-charset", ""),
        "psu-accept-encoding": request_headers.get("accept-encoding", ""),
        "psu-accept-language": request_headers.get("accept-language", ""),
    }
    canonical = {
        "psu-ip-address": "Psu-Ip-Address",
        "psu-user-agent": "Psu-User-Agent",
        "psu-referer": "Psu-Referer",
        "psu-accept": "Psu-Accept",
        "psu-accept-charset": "Psu-Accept-Charset",
        "psu-accept-encoding": "Psu-Accept-Encoding",
        "psu-accept-language": "Psu-Accept-Language",
    }
    wanted = (
        [h.lower() for h in required]
        if required is not None
        else ["psu-ip-address", "psu-user-agent"]
    )
    if not wanted:
        wanted = ["psu-ip-address", "psu-user-agent"]
    if any(not have.get(h) for h in wanted):
        return {}
    return {canonical[h]: have[h] for h in wanted}


# --- sync ---------------------------------------------------------------------------------------


def _free_name(db: Session, user_id: int, name: str) -> str:
    taken = set(
        db.scalars(
            select(Account.name).where(
                Account.user_id == user_id, Account.type == AccountType.ASSET
            )
        )
    )
    candidate, n = name, 2
    while candidate in taken:
        candidate, n = f"{name} ({n})", n + 1
    return candidate


def account_key(info: Mapping[str, Any]) -> str:
    """How an account is recognised across consents: Enable Banking's identification hash
    (stable), else IBAN and currency."""
    iban = info.get("iban")
    if info.get("hash"):
        return str(info["hash"])
    if iban:
        return f"iban:{iban}:{info.get('currency') or 'EUR'}"
    return f"uid:{info.get('uid')}"


_ROLES = {"SVGS": AccountRole.SAVINGS, "CARD": AccountRole.CREDIT_CARD}


def _account_for(
    db: Session, conn: OpenBankingConnection, info: Mapping[str, Any]
) -> tuple[Account | None, bool]:
    """The Tallied account for one of the session's accounts; created on first sight.
    ``None`` = the user chose to ignore it."""
    iban = info.get("iban")
    currency = stated(info.get("currency"))
    key = account_key(info)
    mapping = dict(conn.account_map or {})
    if key in mapping:
        if mapping[key] is None:
            return None, False
        acct = db.get(Account, mapping[key])
        if acct is not None and acct.user_id == conn.user_id:
            return acct, False
    acct = None
    same_iban: list[Account] = []
    if iban:
        same_iban = list(
            db.scalars(
                select(Account).where(
                    Account.user_id == conn.user_id,
                    Account.iban == iban,
                    Account.type.in_(OWN_ACCOUNT_TYPES),
                )
            )
        )
        acct = next((a for a in same_iban if currency in (None, a.currency)), None)
        if acct is not None and acct.id in {v for v in mapping.values() if v}:
            acct = None  # already taken by another of this bank's accounts
    created = False
    if acct is None:
        label = f"··{iban[-4:]}" if iban else (info.get("name") or currency or "account")
        if iban and currency not in (None, "EUR"):
            label = f"{currency} {label}"
        acct = Account(
            user_id=conn.user_id,
            type=AccountType.ASSET,
            role=_ROLES.get(str(info.get("type") or ""), AccountRole.CHECKING),
            name=_free_name(db, conn.user_id, f"{conn.name} {label}"),
            # Several currency accounts can share one IBAN (e.g. Revolut): only the first
            # carries it, so transfers from elsewhere match one account.
            iban=iban if iban and not same_iban else None,
            bic=info.get("bic"),
            currency=currency or currencies.main_currency(db, conn.user_id),
        )
        db.add(acct)
        db.flush()
        created = True
    mapping[key] = acct.id
    conn.account_map = mapping
    return acct, created


def _dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


#: Statuses that are no booking (yet): cancelled, rejected, scheduled.
_SKIP_STATUS = {"CNCL", "RJCT", "SCHD"}
_PENDING_STATUS = {"PDNG", "HOLD"}


def entries_from_transactions(raw: Iterable[Mapping[str, Any]]) -> list[Entry]:
    """Enable Banking transactions → Tallied entries (amounts signed from our side)."""
    out: list[Entry] = []
    for t in raw:
        status = str(t.get("status") or "BOOK").upper()
        if status in _SKIP_STATUS:
            continue
        money = t.get("transaction_amount") or {}
        amount = _dec(money.get("amount"))
        booked = _day(t.get("booking_date")) or _day(t.get("value_date"))
        booked = booked or _day(t.get("transaction_date"))
        if amount is None or booked is None:
            continue
        outgoing = str(t.get("credit_debit_indicator") or "").upper() == "DBIT"
        if t.get("credit_debit_indicator"):
            amount = -abs(amount) if outgoing else abs(amount)
        else:
            outgoing = amount < 0
        party = (t.get("creditor") if outgoing else t.get("debtor")) or {}
        party_account = (t.get("creditor_account") if outgoing else t.get("debtor_account")) or {}
        agent = (t.get("creditor_agent") if outgoing else t.get("debtor_agent")) or {}
        remittance = t.get("remittance_information") or []
        if isinstance(remittance, str):
            remittance = [remittance]
        purpose = " ".join(str(r).strip() for r in remittance if r).strip()
        code = t.get("bank_transaction_code") or {}
        note = str(t.get("note") or "").strip()
        ref = t.get("entry_reference") or t.get("transaction_id")
        extra: dict[str, Any] = {}
        if t.get("merchant_category_code"):
            extra["mcc"] = str(t["merchant_category_code"])
        if t.get("exchange_rate"):
            extra["exchange_rate"] = t["exchange_rate"]
        out.append(
            Entry(
                booking_date=booked,
                value_date=_day(t.get("value_date")),
                amount=amount,
                currency=stated(money.get("currency")) or "",  # none: the account's
                counterparty_name=(party.get("name") or None),
                counterparty_iban=ledger.normalize_iban(party_account.get("iban")) or None,
                counterparty_bic=agent.get("bic_fi") or None,
                purpose=purpose or note,
                booking_text=(code.get("description") or None) if isinstance(code, dict) else None,
                bank_reference=f"eb:{ref}" if ref else None,
                pending=status in _PENDING_STATUS,
                extra=extra,
                original=dict(t),
            )
        )
    return out


#: Balance types in order of preference: booked balances first, as Tallied compares its
#: booked balance (pending bookings excluded).
_BALANCE_ORDER = ("CLBD", "ITBD", "XPCD", "OPBD", "PRCD", "CLAV", "ITAV", "OPAV", "FWAV")


def pick_balance(balances: Iterable[Mapping[str, Any]], currency: str) -> Decimal | None:
    """The balance to compare with; not one the bank gives in another currency."""
    by_type: dict[str, Decimal] = {}
    first: Decimal | None = None
    for b in balances:
        money = b.get("balance_amount") or {}
        amount = _dec(money.get("amount"))
        if amount is None or stated(money.get("currency")) not in (None, currency):
            continue
        first = amount if first is None else first
        by_type.setdefault(str(b.get("balance_type") or "").upper(), amount)
    for kind in _BALANCE_ORDER:
        if kind in by_type:
            return by_type[kind]
    return first


def _align_opening_balance(db: Session, acct: Account, bank_balance: Decimal) -> None:
    """Make Tallied's balance equal the bank's by setting the opening balance."""
    acct.opening_balance = Decimal(0)
    db.flush()
    ours = ledger.balances(db, acct.user_id, [acct.id], include_pending=False).get(
        acct.id, Decimal(0)
    )
    acct.opening_balance = bank_balance - ours
    first = db.scalar(select(func.min(Transaction.date)).where(ledger.touching(acct.id)))
    acct.opening_date = (first - timedelta(days=1)) if first else date.today()
    db.flush()


def _expired(e: Exception) -> bool:
    return isinstance(e, ApiError) and e.code == "EXPIRED_SESSION"


def _rate_limited(e: Exception) -> bool:
    return isinstance(e, ApiError) and (e.code == "ASPSP_RATE_LIMIT_EXCEEDED" or e.status == 429)


def _explain(e: Exception) -> str:
    if isinstance(e, ApiError):
        if e.code == "EXPIRED_SESSION":
            return "The bank's approval has ended. Connect again to renew it."
        if _rate_limited(e):
            return (
                "The bank's limit on unattended fetches is reached for today. "
                "Tallied tries again later; a sync you start yourself isn't limited."
            )
        if e.code == "ASPSP_TIMEOUT":
            return "The bank didn't answer in time. Try again later."
        if e.status == 401:
            return (
                "Enable Banking refused Tallied's request: check the application ID and key "
                "(Settings → Banks), or connect again if the approval ended."
            )
        if e.code == "WRONG_TRANSACTIONS_PERIOD":
            return "The bank doesn't offer transactions that far back."
        detail = f"{e.code}: {e.message}" if e.code else e.message
        return f"Enable Banking said: {detail}"[:500]
    if isinstance(e, OpenBankingError):
        return str(e)
    text = str(e) or type(e).__name__
    return text[:500]


def _auth_required(db: Session, conn: OpenBankingConnection, interactive: bool) -> None:
    conn.status = "auth_required"
    conn.status_message = "The bank's approval has ended. Connect again to renew it."
    conn.last_sync_at = datetime.now(UTC)
    if not interactive:
        emit(
            db,
            conn.user_id,
            "bank.tan_required",
            f"{conn.name}: approval needed",
            "Your bank's approval for Tallied has ended. Open Tallied and connect again.",
            data={"open_banking_connection_id": conn.id, "key": f"eb:{conn.id}:{date.today()}"},
            link="/settings/banks",
        )
    db.flush()


def _fail(db: Session, conn: OpenBankingConnection, message: str, interactive: bool) -> None:
    conn.status = "error"
    conn.status_message = message
    conn.last_sync_at = datetime.now(UTC)
    if not interactive:
        emit(
            db,
            conn.user_id,
            "bank.sync_failed",
            f"{conn.name}: sync failed",
            message,
            data={"open_banking_connection_id": conn.id},
            link="/settings/banks",
        )
    db.flush()


def sync_connection(
    db: Session,
    connection_id: int,
    *,
    interactive: bool = False,
    history_days: int | None = None,
    request_headers: Mapping[str, str] | None = None,
    client_ip: str | None = None,
) -> SyncResult | None:
    """Sync one connection. Interactive callers get errors raised as OpenBankingError."""
    conn = db.get(OpenBankingConnection, connection_id)
    if conn is None or not conn.enabled:
        return None
    if not interactive and conn.status == "auth_required":
        return None  # wait for the user
    sid = _session_id(conn)
    if sid and not conn.session_accounts:
        message = _no_accounts(db, conn)
        _fail(db, conn, message, interactive)
        if interactive:
            raise OpenBankingError(message)
        return None
    if not sid and not conn.session_accounts and conn.status == "error":
        # Already told why; keep that message until the user approves again.
        if interactive:
            raise OpenBankingError(conn.status_message or "Connect to the bank first.")
        return None
    if not sid or (conn.valid_until and conn.valid_until <= datetime.now(UTC)):
        if sid or conn.last_success_at:
            _auth_required(db, conn, interactive)
        if interactive:
            raise OpenBankingError("Connect to the bank first: it needs your approval.")
        return None
    if not _readable(conn):
        # Nothing changes until the user approves again, so no notification per sync.
        message = _unreadable(db, conn)
        conn.last_sync_at = datetime.now(UTC)
        db.flush()
        if interactive:
            raise OpenBankingError(message)
        return None
    try:
        client = make_client(db)
    except OpenBankingError as e:
        _fail(db, conn, str(e), interactive)
        if interactive:
            raise
        return None
    psu: dict[str, str] = {}
    if interactive and request_headers is not None:
        aspsp = _aspsp(db, conn.aspsp_name, conn.aspsp_country)
        required = aspsp.get("required_psu_headers") if aspsp else None
        psu = psu_headers(request_headers, client_ip, required)
    try:
        with client:
            result = _sync(db, conn, client, psu, history_days)
    except Exception as e:
        if _expired(e):
            _auth_required(db, conn, interactive)
            if interactive:
                raise OpenBankingError(_explain(e)) from e
            return None
        if _rate_limited(e) and not interactive:
            # Not an error the user must act on: try again at the next interval.
            conn.status_message = _explain(e)
            conn.last_sync_at = datetime.now(UTC)
            db.flush()
            return None
        log.exception("Enable Banking sync of connection %s failed", connection_id)
        _fail(db, conn, _explain(e), interactive)
        if interactive:
            raise OpenBankingError(_explain(e)) from e
        return None
    now = datetime.now(UTC)
    conn.status = "ok"
    conn.status_message = None
    conn.last_sync_at = conn.last_success_at = now
    db.flush()
    return result


def _sync(
    db: Session,
    conn: OpenBankingConnection,
    client: Client,
    psu: dict[str, str],
    history_days: int | None,
) -> SyncResult:
    result = SyncResult(connection_id=conn.id)
    today = date.today()
    totals = ImportStats()
    for info in conn.session_accounts or []:
        uid = info.get("uid")
        if not uid:
            continue
        acct, created = _account_for(db, conn, info)
        if acct is None:
            continue
        had_history = not created and db.scalar(
            select(func.count(Transaction.id)).where(
                Transaction.user_id == conn.user_id,
                ledger.touching(acct.id),
            )
        )
        usual: date | None = None
        if history_days:
            start: date | None = today - timedelta(days=history_days)
        elif conn.last_success_at and had_history:
            usual = conn.last_success_at.date() - timedelta(days=OVERLAP_DAYS)
            start = unlisted.fetch_start(db, acct, "enablebanking", usual)
        else:
            start = None  # as far back as the bank goes
        raw = list(
            client.transactions(
                uid, date_from=start, strategy=None if start else "longest", psu=psu or None
            )
        )
        entries = entries_from_transactions(raw)
        first = min((e.booking_date for e in entries), default=start or today)
        if not had_history and not stated(info.get("currency")):
            ledger.settle_currency(db, acct, [e.currency for e in entries])
        _batch, stats = import_entries(
            db,
            conn.user_id,
            acct,
            entries,
            source="enablebanking",
            filename=f"{conn.name} {first}–{today}",
            absorb=True,
            complete_since=(start or first) if client.complete else None,
            settled_before=usual,
        )
        acct = ledger.get_account(db, conn.user_id, stats.account_id or acct.id)
        for k in (
            "total",
            "created",
            "duplicates",
            "transfers_matched",
            "pending_replaced",
            "pending_removed",
            "merged",
        ):
            setattr(totals, k, getattr(totals, k) + getattr(stats, k))
        totals.errors.extend(stats.errors)

        bank_balance: Decimal | None = None
        try:
            bank_balance = pick_balance(client.balances(uid, psu=psu or None), acct.currency)
        except ApiError as e:
            if _expired(e):
                raise
            log.info("balance for account %s unavailable: %s", acct.id, e)
        if bank_balance is not None and not had_history:
            _align_opening_balance(db, acct, bank_balance)
        elif bank_balance is not None:
            ledger.follow_bank(db, acct, bank_balance)
        ours = ledger.balances(db, conn.user_id, [acct.id], include_pending=False).get(acct.id)
        iban = info.get("iban") or ""
        result.accounts.append(
            {
                "account_id": acct.id,
                "name": acct.name,
                "iban_last4": iban[-4:],
                "currency": acct.currency,
                "created": created,
                "imported": stats.created,
                "bank_balance": str(bank_balance) if bank_balance is not None else None,
                "balance": str(ours) if ours is not None else None,
                "in_sync": bank_balance is None or ours == bank_balance,
            }
        )
    result.stats = {k: v for k, v in totals.as_dict().items() if k != "errors"}
    return result


__all__ = [
    "OpenBankingError",
    "OpenBankingUnavailable",
    "SyncResult",
    "app_status",
    "available",
    "end_session",
    "entries_from_transactions",
    "finish_auth",
    "list_aspsps",
    "set_app",
    "start_auth",
    "sync_connection",
]
