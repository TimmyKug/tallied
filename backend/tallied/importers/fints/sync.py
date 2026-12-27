"""FinTS synchronisation: fetch statements for a bank connection and import them.

The flow, for both the worker (unattended) and the UI (interactive):

1. Open one FinTS dialog. If the bank wants strong customer authentication (SCA) for it,
   interactive callers get a :class:`TanChallenge` back and confirm it with :func:`submit_tan`
   (or poll it for app-based "decoupled" approval); unattended syncs record the connection as
   ``tan_required`` and emit a ``bank.tan_required`` event instead.
2. List the SEPA accounts and map each IBAN to a Tallied asset account (created on first sight).
3. Fetch camt.052 statements (booked and pending), or MT940 if the bank has no camt, since the
   last successful sync with a few days of overlap. Duplicates are dropped by the importer.
4. Fetch the bank-reported balance. On the first sync of a new account, set its opening
   balance so Tallied's balance matches the bank's exactly.
5. For depot accounts the bank offers holdings for (HKWPD), store today's holdings snapshot;
   the depot is then valued at market value (:mod:`tallied.domain.holdings`).

The steps run through a :class:`_Runner` that remembers finished steps, so after a TAN the
same procedure is re-run inside the resumed dialog and continues where it stopped.

Everything here is read-only; see :mod:`tallied.importers.fints.guard`.
"""

from __future__ import annotations

import base64
import logging
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tallied.config import get_settings
from tallied.db import get_sessionmaker
from tallied.db.models import (
    Account,
    AccountRole,
    AccountType,
    AppSetting,
    BankConnection,
    Transaction,
)
from tallied.domain import currencies, holdings, ledger
from tallied.domain.currency_codes import stated
from tallied.importers import unlisted
from tallied.importers.base import Entry
from tallied.importers.camt import parse_camt
from tallied.importers.fints import guard
from tallied.importers.mt940_import import entries_from_transactions
from tallied.importers.pipeline import ImportStats, import_entries
from tallied.notify.events import emit
from tallied.security import SecretBox

log = logging.getLogger(__name__)

#: How long a confirmed SCA usually lasts for account information (PSD2 RTS art. 10:
#: 90 days, extended to 180 days in 2023; banks differ, so assume the shorter).
SCA_DAYS = 90
#: Overlap with the previous sync, to catch late bookings with an older booking date.
OVERLAP_DAYS = 10
#: First sync: ask for this much history. Banks return what they keep.
FIRST_SYNC_DAYS = 365 * 10
#: Interactive challenges expire after this long.
PENDING_TTL = timedelta(minutes=10)


class FintsError(RuntimeError):
    """A user-presentable FinTS problem."""


class FintsUnavailable(FintsError):
    pass


@dataclass
class TanChallenge:
    connection_id: int
    token: str
    text: str
    decoupled: bool
    image: str | None = None  # data: URI for photoTAN / chipTAN QR

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": "tan_required",
            "connection_id": self.connection_id,
            "token": self.token,
            "challenge": self.text,
            "decoupled": self.decoupled,
            "image": self.image,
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


class _NeedTan(Exception):
    def __init__(self, response: Any):
        self.response = response


class _Runner:
    """Runs FinTS calls once each, remembering results across TAN interruptions."""

    def __init__(self) -> None:
        self.results: dict[str, Any] = {}
        self.pending_key: str | None = None

    def call(self, key: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        from fints.client import NeedTANResponse

        if key in self.results:
            return self.results[key]
        result = fn(*args, **kwargs)
        if isinstance(result, NeedTANResponse):
            self.pending_key = key
            raise _NeedTan(result)
        self.results[key] = result
        return result


@dataclass
class _Pending:
    client: Any
    dialog_data: bytes
    challenge: Any
    runner: _Runner
    token: str
    history_days: int | None
    created: datetime = field(default_factory=lambda: datetime.now(UTC))


# Interactive TAN flows live in the API process only; a restart simply asks again.
_pending: dict[int, _Pending] = {}
_lock = threading.Lock()


def _box() -> SecretBox:
    key = get_settings().secret_key
    if not key:
        raise FintsUnavailable(
            "TALLIED_SECRET_KEY is not set, so bank credentials can't be stored. "
            "Generate one with `tallied gen-key`."
        )
    return SecretBox(key)


PRODUCT_ID_KEY = "fints_product_id"
_PRODUCT_ID_RE = re.compile(r"[0-9A-Za-z]{8,30}")


def _stored_product_id(db: Session) -> str | None:
    row = db.get(AppSetting, PRODUCT_ID_KEY)
    if row is None or not row.secret or not get_settings().secret_key:
        return None
    try:
        return _box().decrypt(row.secret).decode()
    except Exception:  # secret key changed: the stored value is unusable
        log.warning("stored FinTS product ID can't be decrypted (secret key changed?)")
        return None


def product_id(db: Session | None = None) -> str | None:
    """The FinTS product ID, entered by an admin in Settings → Banks."""
    if db is None:
        with get_sessionmaker()() as session:
            return _stored_product_id(session)
    return _stored_product_id(db)


def set_product_id(db: Session, value: str | None, user_id: int | None) -> None:
    """Save (or with None, remove) the product ID made in the app."""
    row = db.get(AppSetting, PRODUCT_ID_KEY)
    if value is None:
        if row is not None:
            db.delete(row)
        db.flush()
        return
    value = "".join(value.split())
    if not _PRODUCT_ID_RE.fullmatch(value):
        raise FintsError(
            "That doesn't look like a FinTS product ID: it should be the registration number "
            "from the Deutsche Kreditwirtschaft (letters and digits, usually 25 characters)."
        )
    if row is None:
        row = AppSetting(key=PRODUCT_ID_KEY)
        db.add(row)
    row.secret = _box().encrypt(value.encode())
    row.updated_by = user_id
    db.flush()


def fints_enabled(db: Session | None = None) -> bool:
    return bool(get_settings().secret_key and product_id(db))


def encrypt_pin(pin: str) -> bytes:
    return _box().encrypt(pin.encode())


def make_client(conn: BankConnection) -> Any:
    """A python-fints client for this connection, with the read-only guard installed."""
    product = product_id()
    if not product:
        raise FintsUnavailable(
            "No FinTS product ID set: an admin enters it in Settings → Banks. "
            "See docs/fints.md for how to register one."
        )
    guard.install()
    from tallied.importers.fints.client import TalliedFinTSClient

    box = _box()
    if not conn.pin_encrypted:
        raise FintsError("This connection has no PIN stored.")
    pin = box.decrypt(conn.pin_encrypted).decode()
    state = box.decrypt(conn.client_state) if conn.client_state else None
    client = TalliedFinTSClient(
        conn.blz,
        conn.login,
        pin,
        conn.server_url,
        customer_id=conn.customer_id or None,
        product_id=product,
        from_data=state,
    )
    _record_bank_messages(client)
    if conn.tan_mechanism:
        _use_mechanism(client, conn.tan_mechanism)
    if conn.tan_medium:
        client.selected_tan_medium = conn.tan_medium
    return client


def _use_mechanism(client: Any, mechanism: str) -> None:
    """Select the user's TAN method. python-fints looks the method up in the bank's
    parameters (BPD) and the methods the bank allows this login; a client without them (no
    saved state yet) fails with a bare KeyError, so they're fetched first in that case."""
    if mechanism not in client.get_tan_mechanisms():
        try:
            client.fetch_tan_mechanisms()
        except Exception as e:
            raise FintsError(_explain(e, client)) from e
        if mechanism not in client.get_tan_mechanisms():
            raise FintsError(
                f"The bank no longer offers the chosen TAN method ({mechanism}). "
                "Choose it again: Settings → Banks → the connection → TAN method."
            )
    client.set_tan_mechanism(mechanism)


def _record_bank_messages(client: Any) -> None:
    """Keep the bank's status messages (code + text) on the client and log them.

    python-fints neither logs nor raises on the bank's replies to its own setup messages
    (e.g. the system-ID sync), so a refusal there only surfaced as "Could not find
    system_id". With this, errors carry the bank's own reason (see :func:`_explain`).
    """
    from fints.segments.dialog import HIRMG2, HIRMS2

    client.tallied_bank_messages = []
    original = client.process_response_message

    def process(dialog: Any, message: Any, internal_send: bool = True) -> Any:
        for seg in [*message.find_segments(HIRMG2), *message.find_segments(HIRMS2)]:
            for r in seg.responses:
                code, text = str(r.code), str(r.text or "")
                client.tallied_bank_messages.append((code, text))
                level = logging.INFO if code[:1] in ("0", "1") else logging.WARNING
                log.log(level, "bank says: %s %s", code, text)
        return original(dialog, message, internal_send=internal_send)

    client.process_response_message = process


def _bank_reason(client: Any) -> str:
    """The bank's warnings and errors from this session, for the user."""
    msgs = getattr(client, "tallied_bank_messages", None) or []
    seen: list[str] = []
    for code, text in msgs:
        if code[:1] in ("3", "9"):
            line = f"{code} {text}".strip()
            if line not in seen:
                seen.append(line)
    return "; ".join(seen)


def _save_state(conn: BankConnection, client: Any) -> None:
    conn.client_state = _box().encrypt(client.deconstruct(including_private=True))


def _challenge_image(resp: Any) -> str | None:
    matrix = getattr(resp, "challenge_matrix", None)
    if matrix:
        mime, data = matrix
        return f"data:{mime};base64,{base64.b64encode(data).decode()}"
    return None


def _challenge_text(resp: Any) -> str:
    text = getattr(resp, "challenge", None) or ""
    if getattr(resp, "decoupled", False) and not text:
        text = "Please confirm the request in your banking app."
    return str(text)


# --- setup helpers (interactive, before the first sync) -------------------------------------


def list_tan_mechanisms(db: Session, conn: BankConnection) -> list[dict[str, Any]]:
    """Ask the bank which TAN methods this login may use."""
    client = make_client(conn)
    try:
        client.fetch_tan_mechanisms()
        mechanisms = client.get_tan_mechanisms()
    except Exception as e:
        raise FintsError(_explain(e, client)) from e
    _save_state(conn, client)
    out = []
    for sf, p in mechanisms.items():
        out.append(
            {
                "id": sf,
                "name": getattr(p, "name", sf),
                "decoupled": str(getattr(p, "decoupled_max_poll_number", "") or "") != ""
                or "decoupled" in str(getattr(p, "tan_process", "")).lower(),
                "needs_medium": str(getattr(p, "description_required", ""))
                in ("2", "DescriptionRequired.MUST"),
            }
        )
    db.flush()
    return out


def set_tan_mechanism(db: Session, conn: BankConnection, mechanism: str) -> None:
    client = make_client(conn)
    _use_mechanism(client, mechanism)
    conn.tan_mechanism = mechanism
    _save_state(conn, client)
    db.flush()


def list_tan_media(db: Session, conn: BankConnection) -> list[str]:
    client = make_client(conn)
    try:
        if not client.is_tan_media_required():
            return []
        with client:
            _usage, media = client.get_tan_media()
    except Exception as e:
        raise FintsError(_explain(e, client)) from e
    _save_state(conn, client)
    db.flush()
    return [m.tan_medium_name for m in media if getattr(m, "tan_medium_name", None)]


# --- sync ---------------------------------------------------------------------------------


def _account_for(db: Session, conn: BankConnection, sepa: Any) -> tuple[Account | None, bool]:
    """The Tallied account an IBAN maps to; created on first sight. ``None`` = ignored."""
    iban = ledger.normalize_iban(sepa.iban)
    if not iban:
        return None, False
    mapping = dict(conn.account_map or {})
    if iban in mapping:
        if mapping[iban] is None:
            return None, False
        acct = db.get(Account, mapping[iban])
        if acct is not None and acct.user_id == conn.user_id:
            return acct, False
    acct = ledger.find_own_account_by_iban(db, conn.user_id, iban)
    created = False
    if acct is None:
        acct = Account(
            user_id=conn.user_id,
            type=AccountType.ASSET,
            role=AccountRole.CHECKING,
            name=f"{conn.name} ··{iban[-4:]}",
            currency=currencies.main_currency(db, conn.user_id),
            iban=iban,
            bic=getattr(sepa, "bic", None),
            account_number=getattr(sepa, "accountnumber", None),
        )
        db.add(acct)
        db.flush()
        created = True
    mapping[iban] = acct.id
    conn.account_map = mapping
    return acct, created


def _statement_entries(
    runner: _Runner, client: Any, sepa: Any, start: date, iban: str
) -> tuple[list[Entry], str, bool]:
    """Booked and pending entries since ``start``, the source they came from, and whether
    the pending ones could be read.

    There is no end date: banks date pending card payments on the next banking day, so over a
    weekend or a holiday asking for "until today" leaves them out."""
    from fints.exceptions import FinTSUnsupportedOperation

    try:
        booked, pending = runner.call(f"camt:{iban}", client.get_transactions_xml, sepa, start)
    except FinTSUnsupportedOperation:
        booked, pending = runner.call(f"mt940:{iban}", client.get_transactions_mt940, sepa, start)
        entries = _listed(_mt940_entries(booked), "booked")
        readable = True
        try:
            waiting = _listed(_mt940_entries(pending), "pending")
        except Exception:  # an unusual text here mustn't cost the booked ones
            log.warning("couldn't read the pending bookings (MT940)", exc_info=True)
            waiting, readable = [], False
        for e in waiting:
            e.pending = True
        return *_counted(entries + waiting, "fints-mt940"), readable
    entries: list[Entry] = []
    # python-fints lists one "pending" entry per response page, None when a page has none.
    booked = [doc for doc in booked or [] if doc]
    pending = [doc for doc in pending or [] if doc]
    for doc in booked:
        for st in parse_camt(doc):
            entries.extend(_listed(st.entries, "booked"))
    for doc in pending:
        for st in parse_camt(doc):
            for e in _listed(st.entries, "pending"):
                e.pending = True
                entries.append(e)
    return *_counted(entries, "fints-camt"), True


def _mt940_entries(text: str) -> list[Entry]:
    from fints.utils import mt940_to_array

    if not text.strip():
        return []
    text = text.replace("@@", "\r\n")  # as mt940_to_array does
    return entries_from_transactions(mt940_to_array(text), text)


def _listed(entries: list[Entry], where: str) -> list[Entry]:
    """Keep with the original data which of the bank's two lists an entry was in."""
    for e in entries:
        e.original = {"list": where, **(e.original or {})}
    return entries


def _counted(entries: list[Entry], source: str) -> tuple[list[Entry], str]:
    """``entries``, with the ones dated after today pending. Some banks list those among the
    booked ones, but they are only booked on that day."""
    today = date.today()
    for e in entries:
        e.pending = e.pending or e.booking_date > today
    for e in entries:
        if e.pending or e.booking_date > today - timedelta(days=4):
            # What the bank says about recent payments, to see why one is (not) pending. No
            # names, texts or amounts.
            log.info(
                "%s: %s entry, status %s, dated %s, value %s, code %s, %s reference",
                source,
                "pending" if e.pending else "booked",
                e.extra.get("bank_status") or "-",
                e.booking_date,
                e.value_date,
                e.extra.get("bank_code") or e.extra.get("transaction_code"),
                "with" if e.bank_reference else "no",
            )
    waiting = sum(e.pending for e in entries)
    log.info("%s: %s booked, %s pending", source, len(entries) - waiting, waiting)
    return entries, source


def _run(
    db: Session, conn: BankConnection, client: Any, runner: _Runner, history_days: int | None
) -> SyncResult:
    result = SyncResult(connection_id=conn.id)
    if client.init_tan_response is not None and "init" not in runner.results:
        runner.pending_key = "init"
        raise _NeedTan(client.init_tan_response)
    runner.results.setdefault("init", True)

    today = date.today()
    if history_days:
        start = today - timedelta(days=history_days)
    elif conn.last_success_at:
        start = conn.last_success_at.date() - timedelta(days=OVERLAP_DAYS)
    else:
        start = today - timedelta(days=FIRST_SYNC_DAYS)

    totals = ImportStats()
    sepa_accounts = runner.call("accounts", client.get_sepa_accounts) or []
    for sepa in sepa_accounts:
        acct, created = _account_for(db, conn, sepa)
        if acct is None:
            continue
        iban = acct.iban or ""
        had_history = created is False and db.scalar(
            select(func.count(Transaction.id)).where(
                Transaction.user_id == conn.user_id,
                ledger.touching(acct.id),
            )
        )
        since = start if history_days else unlisted.fetch_start(db, acct, "fints", start)
        entries, source, readable = _statement_entries(runner, client, sepa, since, iban)
        if not had_history:  # FinTS doesn't name an account's currency
            ledger.settle_currency(db, acct, [e.currency for e in entries])
        _batch, stats = import_entries(
            db,
            conn.user_id,
            acct,
            entries,
            source=source,
            filename=f"{conn.name} {since}–{today}",
            absorb=True,
            complete_since=since if readable else None,
            settled_before=None if history_days else start,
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
            bal = runner.call(f"balance:{iban}", client.get_balance, sepa)
            if bal is not None:
                bank_balance = Decimal(str(bal.amount.amount))
        except Exception as e:
            if isinstance(e, _NeedTan):
                raise
            log.info("balance for %s unavailable: %s", iban[-4:], e)
        if bank_balance is not None and not had_history:
            _align_opening_balance(db, acct, bank_balance)
        elif bank_balance is not None:
            ledger.follow_bank(db, acct, bank_balance)
        ours = ledger.balances(db, conn.user_id, [acct.id], include_pending=False).get(acct.id)
        result.accounts.append(
            {
                "account_id": acct.id,
                "name": acct.name,
                "iban_last4": iban[-4:],
                "created": created,
                "imported": stats.created,
                "bank_balance": str(bank_balance) if bank_balance is not None else None,
                "balance": str(ours) if ours is not None else None,
                "in_sync": bank_balance is None or ours == bank_balance,
            }
        )
    bic = next((getattr(a, "bic", None) for a in sepa_accounts if getattr(a, "bic", None)), None)
    for depot, info in _depot_accounts(runner, client, bic):
        acct, created = _depot_account_for(db, conn, depot, info)
        if acct is None:
            continue
        key = f"holdings:{depot.accountnumber}"
        try:
            found = runner.call(key, client.get_holdings, depot) or []
        except _NeedTan:
            raise
        except Exception as e:
            log.info("holdings for depot ··%s unavailable: %s", depot.accountnumber[-4:], e)
            continue
        positions, valued = holdings.from_fints(list(found), today)
        holdings.replace_snapshot(db, acct, positions, valued, source="fints")
        result.accounts.append(
            {
                "account_id": acct.id,
                "name": acct.name,
                "iban_last4": depot.accountnumber[-4:],
                "created": created,
                "imported": 0,
                "holdings": len(positions),
                "bank_balance": None,
                "balance": str(sum((p.market_value for p in positions), Decimal(0))),
                "in_sync": True,
            }
        )
    result.stats = {k: v for k, v in totals.as_dict().items() if k != "errors"}
    return result


def _depot_accounts(runner: _Runner, client: Any, bic: str | None) -> list[tuple[Any, dict]]:
    """Accounts the bank lets this login fetch holdings for (from the UPD)."""
    if not hasattr(client, "get_holdings") or not hasattr(client, "get_information"):
        return []
    from fints.client import FinTSOperations
    from fints.models import SEPAAccount

    info = runner.call("information", client.get_information) or {}
    out = []
    for acc in info.get("accounts", []):
        ops = acc.get("supported_operations") or {}
        number = acc.get("account_number")
        bank = acc.get("bank_identifier")
        if not ops.get(FinTSOperations.GET_HOLDINGS) or not number or bank is None:
            continue
        # python-fints derives the country code from the BIC; depots often have none.
        depot = SEPAAccount(
            iban=acc.get("iban"),
            bic=bic or "XXXXDEXX",
            accountnumber=str(number),
            subaccount=acc.get("subaccount_number"),
            blz=getattr(bank, "bank_code", None),
        )
        out.append((depot, acc))
    return out


def _depot_account_for(
    db: Session, conn: BankConnection, depot: Any, info: dict
) -> tuple[Account | None, bool]:
    """The Tallied depot account for a FinTS depot number; created on first sight."""
    key = f"depot:{depot.accountnumber}"
    mapping = dict(conn.account_map or {})
    if key in mapping:
        if mapping[key] is None:
            return None, False
        acct = db.get(Account, mapping[key])
        if acct is not None and acct.user_id == conn.user_id:
            return acct, False
    acct = db.scalar(
        select(Account).where(
            Account.user_id == conn.user_id,
            Account.type == AccountType.ASSET,
            Account.account_number == depot.accountnumber,
        )
    )
    created = False
    if acct is None:
        product = (info.get("product_name") or "Depot").strip()[:60]
        acct = Account(
            user_id=conn.user_id,
            type=AccountType.ASSET,
            role=AccountRole.DEPOT,
            name=f"{conn.name} {product} ··{depot.accountnumber[-4:]}",
            account_number=depot.accountnumber,
            currency=stated(info.get("currency")) or currencies.main_currency(db, conn.user_id),
        )
        db.add(acct)
        db.flush()
        created = True
    mapping[key] = acct.id
    conn.account_map = mapping
    return acct, created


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


def _where(e: Exception) -> str:
    """Where our own error was raised (file and line), so a report from a phone is enough."""
    tb = e.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    if tb is None:
        return ""
    return f" (at {Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno})"


def _explain(e: Exception, client: Any = None) -> str:
    """A message for the user. When the bank refused (9xxx), its reason leads and the
    library's own error (e.g. "Could not find system_id") only goes to the log. When it only
    sent warnings and notes (3xxx), the failure was on our side, so that error is shown."""
    text = str(e) or type(e).__name__
    reason = _bank_reason(client) if client is not None else ""
    seen = f"{reason} {text}"
    lowered = seen.lower()
    if "9078" in seen:
        return (
            "The bank refused Tallied's FinTS product ID (9078: software not registered). "
            "Check that it matches your registration exactly (Settings → Banks → FinTS "
            "product ID); a new registration can also take a while before banks accept it."
            + (f" The bank said: {reason}" if reason else "")
        )
    if "9910" in seen or "9931" in seen or ("pin" in lowered and "falsch" in lowered):
        return "The bank refused the login or PIN." + (
            f" The bank said: {reason}" if reason else ""
        )
    codes = [code for code, _text in getattr(client, "tallied_bank_messages", None) or []]
    if reason and any(code[:1] == "9" for code in codes):
        return f"The bank refused the request. It said: {reason}"[:500]
    if reason:
        # Only warnings and notes (3xxx): the bank didn't refuse, Tallied failed afterwards.
        return f"Sync failed in Tallied: {text}{_where(e)}. The bank's notes: {reason}"[:500]
    if "9800" in text or "dialog abgebrochen" in lowered:
        return f"The bank ended the dialog: {text}"[:500]
    return text[:500]


def _finish_ok(
    db: Session, conn: BankConnection, client: Any, result: SyncResult, sca_confirmed: bool
) -> None:
    now = datetime.now(UTC)
    conn.status = "ok"
    conn.status_message = None
    conn.last_sync_at = conn.last_success_at = now
    if sca_confirmed or conn.sca_valid_until is None:
        conn.sca_valid_until = date.today() + timedelta(days=SCA_DAYS)
    _save_state(conn, client)
    created = result.stats.get("created", 0)
    if created:
        log.info("connection %s: %s new transactions", conn.id, created)
    db.flush()


def _fail(db: Session, conn: BankConnection, message: str, interactive: bool) -> None:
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
            data={"connection_id": conn.id},
            link="/settings/banks",
        )
    db.flush()


def _tan_needed(
    db: Session,
    conn: BankConnection,
    client: Any,
    runner: _Runner,
    need: _NeedTan,
    interactive: bool,
    history_days: int | None,
) -> TanChallenge | None:
    if not interactive:
        client.pause_dialog()  # don't send HKEND for a dialog the bank is waiting on
        conn.status = "tan_required"
        conn.status_message = "The bank needs a fresh approval. Open Tallied and sync once."
        conn.last_sync_at = datetime.now(UTC)
        emit(
            db,
            conn.user_id,
            "bank.tan_required",
            f"{conn.name}: approval needed",
            "Your bank wants you to confirm access again. Open Tallied and start a sync.",
            data={"connection_id": conn.id, "key": f"tan:{conn.id}:{date.today()}"},
            link="/settings/banks",
        )
        db.flush()
        return None
    dialog_data = client.pause_dialog()
    token = secrets.token_urlsafe(16)
    with _lock:
        _pending[conn.id] = _Pending(
            client=client,
            dialog_data=dialog_data,
            challenge=need.response,
            runner=runner,
            token=token,
            history_days=history_days,
        )
    conn.status = "tan_required"
    db.flush()
    return TanChallenge(
        conn.id,
        token,
        _challenge_text(need.response),
        bool(getattr(need.response, "decoupled", False)),
        _challenge_image(need.response),
    )


def sync_connection(
    db: Session, connection_id: int, *, interactive: bool = False, history_days: int | None = None
) -> SyncResult | TanChallenge | None:
    """Sync one connection. Interactive callers may get a :class:`TanChallenge` back."""
    conn = db.get(BankConnection, connection_id)
    if conn is None or not conn.enabled:
        return None
    if not interactive and conn.status == "tan_required":
        return None  # wait for the user; retrying would only annoy the bank
    try:
        client = make_client(conn)
    except FintsError as e:
        _fail(db, conn, str(e), interactive)
        if interactive:
            raise
        return None
    runner = _Runner()
    try:
        with client:
            try:
                result = _run(db, conn, client, runner, history_days)
            except _NeedTan as need:
                return _tan_needed(db, conn, client, runner, need, interactive, history_days)
        _finish_ok(db, conn, client, result, sca_confirmed=False)
        return result
    except FintsError:
        raise
    except Exception as e:
        log.exception("FinTS sync of connection %s failed", connection_id)
        _fail(db, conn, _explain(e, client), interactive)
        if interactive:
            raise FintsError(_explain(e, client)) from e
        return None


def _follow_resumed_dialog(client: Any) -> None:
    """Point a paged fetch that was waiting for approval at the resumed dialog.

    python-fints remembers the dialog a paged fetch (statements, holdings) started on, and
    fetches the next page (bank note 3040) on it. After a TAN, that dialog is the paused one
    and ``resume_dialog`` has replaced it with a new object, so the next page failed with
    "Cannot init() a paused dialog". Drop this once python-fints follows the standing dialog.
    """
    if getattr(client, "_touchdown_dialog", None) is not None:
        client._touchdown_dialog = client._standing_dialog


def submit_tan(
    db: Session, connection_id: int, token: str, tan: str = ""
) -> SyncResult | TanChallenge:
    """Answer (or, for decoupled approval, poll) a pending challenge and continue the sync."""
    with _lock:
        pending = _pending.get(connection_id)
    if pending is None or not secrets.compare_digest(pending.token, token):
        raise FintsError("This approval request has expired. Start the sync again.")
    if datetime.now(UTC) - pending.created > PENDING_TTL:
        with _lock:
            _pending.pop(connection_id, None)
        raise FintsError("This approval request has expired. Start the sync again.")
    conn = db.get(BankConnection, connection_id)
    if conn is None:
        raise FintsError("Unknown connection.")
    from fints.client import NeedTANResponse

    client, runner = pending.client, pending.runner
    try:
        with client.resume_dialog(pending.dialog_data):
            _follow_resumed_dialog(client)
            response = client.send_tan(pending.challenge, tan)
            if isinstance(response, NeedTANResponse):
                # Decoupled approval not given yet: keep waiting in the same dialog.
                pending.dialog_data = client.pause_dialog()
                pending.challenge = response
                return TanChallenge(
                    conn.id,
                    pending.token,
                    _challenge_text(response),
                    bool(getattr(response, "decoupled", False)),
                    _challenge_image(response),
                )
            if runner.pending_key and runner.pending_key != "init":
                runner.results[runner.pending_key] = response
            elif runner.pending_key == "init":
                runner.results["init"] = True
                client.init_tan_response = None
            runner.pending_key = None
            try:
                result = _run(db, conn, client, runner, pending.history_days)
            except _NeedTan as need:
                with _lock:
                    _pending.pop(connection_id, None)
                challenge = _tan_needed(db, conn, client, runner, need, True, pending.history_days)
                assert challenge is not None
                return challenge
        with _lock:
            _pending.pop(connection_id, None)
        _finish_ok(db, conn, client, result, sca_confirmed=True)
        return result
    except Exception as e:
        with _lock:
            _pending.pop(connection_id, None)
        log.exception("FinTS TAN step for connection %s failed", connection_id)
        _fail(db, conn, _explain(e, client), True)
        raise FintsError(_explain(e, client)) from e


def cancel_pending(connection_id: int) -> None:
    with _lock:
        _pending.pop(connection_id, None)


def expire_pending() -> None:
    cutoff = datetime.now(UTC) - PENDING_TTL
    with _lock:
        for cid in [c for c, p in _pending.items() if p.created < cutoff]:
            _pending.pop(cid, None)


__all__ = [
    "FintsError",
    "FintsUnavailable",
    "SyncResult",
    "TanChallenge",
    "cancel_pending",
    "encrypt_pin",
    "fints_enabled",
    "list_tan_mechanisms",
    "list_tan_media",
    "set_tan_mechanism",
    "submit_tan",
    "sync_connection",
]
