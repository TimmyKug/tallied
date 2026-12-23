"""Trade Republic sync: log in through pytr, read the timeline and the depot, import them.

The flow, for both the worker (unattended) and the UI (interactive):

1. Log in once, interactively: phone number and PIN start a web login, which Trade Republic
   confirms in its app (or with an authenticator code). The web session's cookies are kept,
   encrypted, so later syncs need no confirmation until Trade Republic ends the session.
   Then interactive syncs get a :class:`LoginChallenge` again, and unattended ones mark the
   connection ``login_required`` and emit a ``bank.tan_required`` event.
2. Read the timeline since the last sync (all of it the first time). pytr's own parser
   (:class:`pytr.event.Event`) classifies each event and reads shares, fees and taxes.
3. Import the cash side into a "Trade Republic" account. Buys, sells and savings plans are
   transfers between that account and a "Trade Republic Depot" account, so investing is
   neither income nor spending; their fees and taxes are separate expenses. Card payments,
   transfers, interest and dividends are ordinary bookings.
4. Store today's depot positions as a holdings snapshot; the depot is valued at market value.

Everything here is read-only; see :mod:`tallied.importers.traderepublic.guard`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from tallied.config import get_settings
from tallied.db.models import Account, AccountRole, AccountType, BrokerConnection
from tallied.domain import holdings, ledger
from tallied.importers.base import Entry
from tallied.importers.pipeline import import_entries
from tallied.importers.traderepublic import guard
from tallied.notify.events import emit
from tallied.security import SecretBox

log = logging.getLogger(__name__)

SOURCE = "traderepublic"
#: Overlap with the previous sync, to catch events that changed after it (pending → booked).
OVERLAP_DAYS = 10
#: Interactive logins expire after this long (Trade Republic's own window is about 2 min).
PENDING_TTL = timedelta(minutes=5)
#: Give up on a timeline download after this long.
TIMELINE_TIMEOUT = 15 * 60
#: Trade Republic books in German time; a card payment at 00:30 belongs to that day.
TZ = ZoneInfo("Europe/Berlin")

CATEGORY_INTEREST = "Income / Interest & dividends"
CATEGORY_BONUS = "Income / Other income"
CATEGORY_FEES = "Fees & taxes / Bank fees"
CATEGORY_TAXES = "Fees & taxes / Taxes"


class TradeRepublicError(RuntimeError):
    """A user-presentable problem."""


class TradeRepublicUnavailable(TradeRepublicError):
    pass


def available() -> bool:
    """pytr is installed (the ``traderepublic`` extra) and secrets can be stored."""
    if not get_settings().secret_key:
        return False
    try:
        import pytr.api  # noqa: F401
    except ImportError:
        return False
    return True


def _box() -> SecretBox:
    key = get_settings().secret_key
    if not key:
        raise TradeRepublicUnavailable(
            "TALLIED_SECRET_KEY is not set, so the login can't be stored. "
            "Generate one with `tallied gen-key`."
        )
    return SecretBox(key)


def encrypt_pin(pin: str) -> bytes:
    return _box().encrypt(pin.encode())


@dataclass
class LoginChallenge:
    connection_id: int
    token: str
    needs_code: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": "login_required",
            "connection_id": self.connection_id,
            "token": self.token,
            "needs_code": self.needs_code,
            "challenge": (
                "Enter the code from your authenticator app."
                if self.needs_code
                else "Confirm the login in the Trade Republic app."
            ),
        }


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


@dataclass
class _Pending:
    api: Any
    token: str
    history_days: int | None
    created: datetime = field(default_factory=lambda: datetime.now(UTC))


# Interactive logins live in the API process only; a restart simply asks again.
_pending: dict[int, _Pending] = {}
_lock = threading.Lock()


# --- client and session ----------------------------------------------------------------------


def make_api(conn: BrokerConnection, *, with_session: bool = True) -> Any:
    """A read-only pytr client for this connection, with its saved session if there is one."""
    if not available():
        raise TradeRepublicUnavailable(
            "Trade Republic sync isn't installed on this server (the `traderepublic` extra), "
            "or TALLIED_SECRET_KEY is not set. See docs/traderepublic.md."
        )
    box = _box()
    if not conn.pin_encrypted:
        raise TradeRepublicError("This connection has no PIN stored.")
    api = guard.make_api(conn.login, box.decrypt(conn.pin_encrypted).decode())
    _quiet(api.log, logging.getLogger("tickers"))
    if with_session and conn.session_state:
        _load_cookies(api, json.loads(box.decrypt(conn.session_state)))
    return api


def _dump_cookies(api: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": c.name,
            "value": c.value,
            "domain": c.domain,
            "path": c.path,
            "secure": c.secure,
            "expires": c.expires,
        }
        for c in api._websession.cookies
    ]


def _load_cookies(api: Any, cookies: list[dict[str, Any]]) -> None:
    for c in cookies:
        api._websession.cookies.set(
            c["name"],
            c["value"],
            domain=c.get("domain"),
            path=c.get("path") or "/",
            secure=bool(c.get("secure")),
            expires=c.get("expires"),
        )


def _save_session(conn: BrokerConnection, api: Any) -> None:
    conn.session_state = _box().encrypt(json.dumps(_dump_cookies(api)).encode())


def _session_expired(e: Exception) -> bool:
    response = getattr(e, "response", None)
    return getattr(response, "status_code", None) in (401, 403)


# --- login ----------------------------------------------------------------------------------


def start_login(
    db: Session, conn: BrokerConnection, history_days: int | None = None
) -> LoginChallenge:
    """Start a web login; Trade Republic asks for confirmation in its app (or a code)."""
    expire_pending()
    api = make_api(conn, with_session=False)
    try:
        api.initiate_weblogin()
    except guard.ForbiddenRequestError:
        raise
    except Exception as e:
        log.info("Trade Republic login for connection %s failed: %s", conn.id, e)
        _fail(db, conn, _explain(e), interactive=True)
        raise TradeRepublicError(_explain(e)) from e
    token = secrets.token_urlsafe(16)
    with _lock:
        _pending[conn.id] = _Pending(api=api, token=token, history_days=history_days)
    conn.status = "login_required"
    conn.status_message = None
    db.flush()
    return LoginChallenge(conn.id, token, bool(api.weblogin_needs_authenticator))


def confirm_login(
    db: Session, connection_id: int, token: str, code: str = ""
) -> SyncResult | LoginChallenge | None:
    """Send the authenticator code, or poll the app confirmation (empty code), then sync."""
    with _lock:
        pending = _pending.get(connection_id)
    if pending is None or not secrets.compare_digest(pending.token, token):
        raise TradeRepublicError("This login request has expired. Start again.")
    if datetime.now(UTC) - pending.created > PENDING_TTL:
        cancel_pending(connection_id)
        raise TradeRepublicError("This login request has expired. Start again.")
    conn = db.get(BrokerConnection, connection_id)
    if conn is None:
        raise TradeRepublicError("Unknown connection.")
    api = pending.api
    try:
        if api.weblogin_needs_authenticator:
            if not code.strip():
                return LoginChallenge(conn.id, pending.token, True)
            api.complete_weblogin(code.strip())
        else:
            # pytr's own complete_weblogin() blocks until confirmed; poll once per request.
            status = api._get_weblogin_process().get("status")
            if status == "PENDING":
                return LoginChallenge(conn.id, pending.token, False)
            if status not in ("CONFIRMED", "COMPLETED"):
                raise TradeRepublicError(f"Trade Republic ended the login ({status}). Start again.")
    except TradeRepublicError as e:
        cancel_pending(connection_id)
        _fail(db, conn, str(e), interactive=True)
        raise
    except Exception as e:
        cancel_pending(connection_id)
        _fail(db, conn, _explain(e), interactive=True)
        raise TradeRepublicError(_explain(e)) from e
    cancel_pending(connection_id)
    _save_session(conn, api)
    conn.status = "ok" if conn.last_success_at else "new"
    db.flush()
    return _sync(db, conn, api, interactive=True, history_days=pending.history_days)


def cancel_pending(connection_id: int) -> None:
    with _lock:
        _pending.pop(connection_id, None)


def expire_pending() -> None:
    cutoff = datetime.now(UTC) - PENDING_TTL
    with _lock:
        for cid in [c for c, p in _pending.items() if p.created < cutoff]:
            _pending.pop(cid, None)


# --- sync -----------------------------------------------------------------------------------


def sync_connection(
    db: Session, connection_id: int, *, interactive: bool = False, history_days: int | None = None
) -> SyncResult | LoginChallenge | None:
    """Sync one connection. Interactive callers get a :class:`LoginChallenge` when the
    session has ended; unattended syncs record ``login_required`` and notify instead."""
    conn = db.get(BrokerConnection, connection_id)
    if conn is None or not conn.enabled:
        return None
    if not interactive and conn.status == "login_required":
        return None  # wait for the user; logging in needs their phone
    try:
        if not conn.session_state:
            if interactive:
                return start_login(db, conn, history_days)
            _login_required(db, conn)
            return None
        api = make_api(conn)
        try:
            api.settings()  # refreshes the session, or tells us it has ended
        except Exception as e:
            if not _session_expired(e):
                raise
            conn.session_state = None
            if interactive:
                return start_login(db, conn, history_days)
            _login_required(db, conn)
            return None
    except TradeRepublicError as e:
        _fail(db, conn, str(e), interactive)
        if interactive:
            raise
        return None
    except Exception as e:
        log.exception("Trade Republic sync of connection %s failed", connection_id)
        _fail(db, conn, _explain(e), interactive)
        if interactive:
            raise TradeRepublicError(_explain(e)) from e
        return None
    return _sync(db, conn, api, interactive=interactive, history_days=history_days)


def _sync(
    db: Session,
    conn: BrokerConnection,
    api: Any,
    *,
    interactive: bool,
    history_days: int | None,
) -> SyncResult | LoginChallenge | None:
    today = datetime.now(TZ).date()
    if history_days:
        since: date | None = today - timedelta(days=history_days)
    elif conn.last_success_at:
        since = conn.last_success_at.date() - timedelta(days=OVERLAP_DAYS)
    else:
        since = None  # first sync: everything Trade Republic has
    try:
        raw_events = fetch_events(api, since)
        positions, cash_balance = fetch_portfolio(api)
    except Exception as e:
        if _session_expired(e):
            conn.session_state = None
            if interactive:
                return start_login(db, conn, history_days)
            _login_required(db, conn)
            return None
        log.exception("Trade Republic sync of connection %s failed", conn.id)
        _fail(db, conn, _explain(e), interactive)
        if interactive:
            raise TradeRepublicError(_explain(e)) from e
        return None

    cash, cash_created = _account_for(db, conn, "cash")
    depot, depot_created = _account_for(db, conn, "depot")
    result = SyncResult(connection_id=conn.id)
    entries = entries_from_events(raw_events, depot.id if depot else None)
    if cash is not None:
        _batch, stats = import_entries(
            db,
            conn.user_id,
            cash,
            entries,
            source=SOURCE,
            filename=f"{conn.name} {since or 'all'}–{today}",
            absorb=True,
        )
        cash = ledger.get_account(db, conn.user_id, stats.account_id or cash.id)
        result.stats = {k: v for k, v in stats.as_dict().items() if k != "errors"}
        if cash_balance is not None and cash_created:
            _align_opening_balance(db, cash, cash_balance)
        ours = ledger.balances(db, conn.user_id, [cash.id], include_pending=False).get(cash.id)
        result.accounts.append(
            {
                "account_id": cash.id,
                "name": cash.name,
                "created": cash_created,
                "imported": stats.created,
                "bank_balance": str(cash_balance) if cash_balance is not None else None,
                "balance": str(ours) if ours is not None else None,
                "in_sync": cash_balance is None or ours == cash_balance,
            }
        )
    if depot is not None:
        holdings.replace_snapshot(db, depot, positions, today, source=SOURCE)
        result.accounts.append(
            {
                "account_id": depot.id,
                "name": depot.name,
                "created": depot_created,
                "imported": 0,
                "holdings": len(positions),
                "bank_balance": None,
                "balance": str(sum((p.market_value for p in positions), Decimal(0))),
                "in_sync": True,
            }
        )
    now = datetime.now(UTC)
    conn.status = "ok"
    conn.status_message = None
    conn.last_sync_at = conn.last_success_at = now
    _save_session(conn, api)
    db.flush()
    return result


def _account_for(db: Session, conn: BrokerConnection, key: str) -> tuple[Account | None, bool]:
    """The cash or depot account of this connection; created on first sight."""
    mapping = dict(conn.account_map or {})
    if key in mapping:
        if mapping[key] is None:
            return None, False  # the user chose to ignore it
        acct = db.get(Account, mapping[key])
        if acct is not None and acct.user_id == conn.user_id:
            return acct, False
    acct = Account(
        user_id=conn.user_id,
        type=AccountType.ASSET,
        role=AccountRole.CHECKING if key == "cash" else AccountRole.DEPOT,
        name=_free_name(db, conn, conn.name if key == "cash" else f"{conn.name} Depot"),
    )
    db.add(acct)
    db.flush()
    mapping[key] = acct.id
    conn.account_map = mapping
    return acct, True


def _free_name(db: Session, conn: BrokerConnection, name: str) -> str:
    from sqlalchemy import select

    taken = set(
        db.scalars(
            select(Account.name).where(
                Account.user_id == conn.user_id, Account.type == AccountType.ASSET
            )
        )
    )
    candidate, n = name, 2
    while candidate in taken:
        candidate, n = f"{name} ({n})", n + 1
    return candidate


def _align_opening_balance(db: Session, acct: Account, balance: Decimal) -> None:
    """Make Tallied's balance equal Trade Republic's by setting the opening balance."""
    from sqlalchemy import func, select

    from tallied.db.models import Transaction

    acct.opening_balance = Decimal(0)
    db.flush()
    ours = ledger.balances(db, acct.user_id, [acct.id], include_pending=False).get(
        acct.id, Decimal(0)
    )
    acct.opening_balance = balance - ours
    first = db.scalar(
        select(func.min(Transaction.date)).where(
            (Transaction.source_id == acct.id) | (Transaction.destination_id == acct.id)
        )
    )
    acct.opening_date = (first - timedelta(days=1)) if first else date.today()
    db.flush()


# --- reading from Trade Republic -------------------------------------------------------------


def fetch_events(api: Any, since: date | None) -> list[dict[str, Any]]:
    """Timeline events (with details) since `since`, or all of them."""
    from pytr.timeline import Timeline

    not_before = (
        datetime.combine(since, datetime.min.time(), tzinfo=TZ).timestamp() if since else 0.0
    )

    async def run(tmp: Path) -> list[dict[str, Any]]:
        timeline = Timeline(api, tmp, not_before=not_before, store_event_database=False)
        _quiet(timeline.log)
        try:
            await asyncio.wait_for(timeline.tl_loop(), TIMELINE_TIMEOUT)
        finally:
            await api.close()
        return list(timeline.events)

    with tempfile.TemporaryDirectory(prefix="tallied-tr-") as tmp:
        return asyncio.run(run(Path(tmp)))


def fetch_portfolio(api: Any) -> tuple[list[holdings.Position], Decimal | None]:
    """Today's depot positions at current prices, and the cash balance."""
    from pytr.tickers import fetch_instrument_details, fetch_tickers

    async def run() -> tuple[list[dict[str, Any]], Any]:
        try:
            await api.compact_portfolio()
            await api.cash()
            portfolio, cash, waiting = None, None, 2
            while waiting:
                sub_id, subscription, response = await asyncio.wait_for(api.recv(), 30)
                await api.unsubscribe(sub_id)
                if subscription["type"] == "compactPortfolioByType":
                    portfolio = response
                elif subscription["type"] == "cash":
                    cash = response
                waiting -= 1
            positions = []
            for cat in (portfolio or {}).get("categories", []):
                for pos in cat.get("positions", []):
                    pos.setdefault("instrumentId", pos.get("isin"))
                    if pos.get("instrumentId"):
                        positions.append(pos)
            if positions:
                await asyncio.wait_for(fetch_instrument_details(api, positions), 60)
                await fetch_tickers(api, positions)
            return positions, cash
        finally:
            await api.close()

    raw, cash = asyncio.run(run())
    return positions_from_portfolio(raw), cash_from_response(cash)


def _quiet(*loggers: logging.Logger) -> None:
    """pytr logs every event it reads (payees, amounts) at info level: keep that out of the
    server's logs, warnings still get through."""
    for lg in loggers:
        lg.setLevel(logging.WARNING)


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def positions_from_portfolio(raw: list[dict[str, Any]]) -> list[holdings.Position]:
    out = []
    for pos in raw:
        isin = str(pos.get("instrumentId") or "").strip().upper()
        quantity = _dec(pos.get("netSize")) or Decimal(0)
        price = _dec(pos.get("price"))
        buy_in = _dec(pos.get("averageBuyIn"))
        if quantity <= 0:
            continue
        value = (price if price is not None else (buy_in or Decimal(0))) * quantity
        out.append(
            holdings.Position(
                name=str(pos.get("name") or isin),
                isin=isin if holdings.valid_isin(isin) else "",
                quantity=quantity,
                price=price,
                market_value=value.quantize(Decimal("0.01")),
                acquisition_price=buy_in,
            )
        )
    return out


def cash_from_response(cash: Any) -> Decimal | None:
    if isinstance(cash, list):
        for c in cash:
            if (c.get("currencyId") or "EUR") == "EUR":
                return _dec(c.get("amount"))
    return None


# --- events → ledger -------------------------------------------------------------------------


def _money(value: float | None) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _shares(value: float | None) -> str:
    return f"{Decimal(str(value)).normalize():f}" if value else ""


def entries_from_events(raw_events: list[dict[str, Any]], depot_id: int | None) -> list[Entry]:
    """Turn timeline events into bookings on the Trade Republic cash account.

    Buys and sells move money between the cash account and the depot: they are transfers,
    never income or spending. Their fees and taxes are booked separately. Shares Trade
    Republic pays for (saveback, bonuses) are income first, then a transfer into the depot.
    Events without money (share transfers, splits, documents) are skipped: the holdings
    snapshot reflects them.
    """
    from pytr.event import ConditionalEventType, Event, PPEventType

    simple: dict[Any, str | None] = {
        PPEventType.DEPOSIT: None,
        PPEventType.REMOVAL: None,
        PPEventType.INTEREST: CATEGORY_INTEREST,
        PPEventType.DIVIDEND: CATEGORY_INTEREST,
        PPEventType.TAXES: CATEGORY_TAXES,
        PPEventType.TAX_REFUND: CATEGORY_TAXES,
    }
    trades = (ConditionalEventType.TRADE_INVOICE, ConditionalEventType.PRIVATE_MARKETS_ORDER)
    out: list[Entry] = []
    for raw in raw_events:
        try:
            ev = Event.from_dict(raw)
        except Exception as e:  # one odd event must not stop the sync
            log.warning("skipping Trade Republic event %s: %s", raw.get("id"), e)
            continue
        if ev.event_type is None or ev.value is None:
            continue
        ref = f"tr:{raw.get('id')}"
        day = ev.date.astimezone(TZ).date()
        pending = str(raw.get("status") or "").upper() == "PENDING"
        kind = str(raw.get("eventType") or "")
        title = (ev.title or "").strip() or "Trade Republic"
        subtitle = str(raw.get("subtitle") or "").strip()
        value = _money(ev.value)
        extra = {"tr_event_type": kind, "isin": ev.isin} if ev.isin else {"tr_event_type": kind}

        base = {"booking_date": day, "pending": pending, "booking_text": subtitle or None}

        def entry(amount: Decimal, suffix: str = "", *, base=base, ref=ref, extra=extra, **kw):
            return Entry(
                amount=amount,
                end_to_end_id=ref + suffix,
                bank_reference=ref + suffix,
                extra=dict(extra),
                **base,
                **kw,
            )

        if ev.event_type in simple:
            if value == 0:
                continue
            purpose = " · ".join(p for p in (subtitle, ev.isin or "") if p)
            out.append(
                entry(
                    value,
                    counterparty_name=title,
                    purpose=purpose,
                    category_hint=simple[ev.event_type],
                )
            )
            continue

        bonus = ev.event_type == ConditionalEventType.SAVEBACK or (
            ev.event_type == ConditionalEventType.PRIVATE_MARKETS_ORDER and ev.note == "1 % Bonus"
        )
        if not bonus and ev.event_type not in trades:
            continue  # no money moved (share transfers, splits, spin-offs)
        if depot_id is None:
            continue  # the user ignores the depot; nothing sensible to book
        shares = _shares(ev.shares)
        isin = f" ({ev.isin})" if ev.isin else ""
        if bonus:
            amount = abs(value)
            if amount == 0:
                continue
            what = f"{shares} × {title}{isin}" if shares else f"{title}{isin}"
            out.append(
                entry(
                    amount,
                    ":bonus",
                    counterparty_name="Trade Republic",
                    purpose=f"{subtitle or 'Bonus'}: {what}",
                    category_hint=CATEGORY_BONUS,
                )
            )
            out.append(
                entry(
                    -amount,
                    counterparty_name=title,
                    purpose=f"Buy {what}",
                    transfer_account_id=depot_id,
                )
            )
            continue
        fees = abs(_money(ev.fees))
        taxes = abs(_money(ev.taxes))
        # What the securities themselves cost or brought; fees and taxes are booked apart.
        trade = value + fees + taxes
        if trade == 0 and fees == 0 and taxes == 0:
            continue
        verb = "Buy" if trade < 0 else "Sell"
        what = f"{shares} × {title}{isin}" if shares else f"{title}{isin}"
        if trade != 0:
            out.append(
                entry(
                    trade,
                    counterparty_name=title,
                    purpose=f"{verb} {what}" + (f" · {subtitle}" if subtitle else ""),
                    transfer_account_id=depot_id,
                )
            )
        if fees:
            out.append(
                entry(
                    -fees,
                    ":fee",
                    counterparty_name="Trade Republic",
                    purpose=f"Order fee: {verb.lower()} {title}",
                    category_hint=CATEGORY_FEES,
                )
            )
        if taxes:
            out.append(
                entry(
                    -taxes,
                    ":tax",
                    counterparty_name="Trade Republic",
                    purpose=f"Tax: {verb.lower()} {title}",
                    category_hint=CATEGORY_TAXES,
                )
            )
    return out


# --- status ---------------------------------------------------------------------------------


def _explain(e: Exception) -> str:
    response = getattr(e, "response", None)
    code = getattr(response, "status_code", None)
    if code in (401, 403):
        return "Trade Republic refused the login: check the phone number and PIN."
    if code == 429:
        return "Trade Republic says there were too many attempts. Wait a while and try again."
    if isinstance(e, TimeoutError | asyncio.TimeoutError):
        return "Trade Republic didn't answer in time. Try again later."
    text = str(e) or type(e).__name__
    return text[:500]


def _login_required(db: Session, conn: BrokerConnection) -> None:
    conn.status = "login_required"
    conn.status_message = "Trade Republic ended the session. Open Tallied and sync once."
    conn.last_sync_at = datetime.now(UTC)
    emit(
        db,
        conn.user_id,
        "bank.tan_required",
        f"{conn.name}: login needed",
        "Trade Republic wants you to log in again. Open Tallied and start a sync.",
        data={"broker_connection_id": conn.id, "key": f"tr-login:{conn.id}:{date.today()}"},
        link="/settings/banks",
    )
    db.flush()


def _fail(db: Session, conn: BrokerConnection, message: str, interactive: bool) -> None:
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
            data={"broker_connection_id": conn.id},
            link="/settings/banks",
        )
    db.flush()


__all__ = [
    "LoginChallenge",
    "SyncResult",
    "TradeRepublicError",
    "TradeRepublicUnavailable",
    "available",
    "cancel_pending",
    "confirm_login",
    "encrypt_pin",
    "entries_from_events",
    "start_login",
    "sync_connection",
]
