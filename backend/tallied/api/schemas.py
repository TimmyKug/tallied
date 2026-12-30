"""Request/response models. Money is a Decimal, serialized as a string in JSON."""

from __future__ import annotations

import datetime as dt
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from tallied.db.models import AccountRole, AccountType, SubscriptionStatus, TransactionType
from tallied.domain.currency_codes import CURRENCIES


def _in_use(code: str) -> str:
    if code not in CURRENCIES:
        raise ValueError("not a currency in use: give its ISO 4217 code, such as EUR")
    return code


CurrencyCode = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True), AfterValidator(_in_use)
]


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# Letters, digits and . _ - @ + (so older email-style logins stay valid), lowercase.
_USERNAME = re.compile(r"[a-z0-9][a-z0-9._@+-]{1,99}")


def check_login(v: str) -> str:
    """Normalise and check a username."""
    v = v.strip().lower()
    if not _USERNAME.fullmatch(v):
        raise ValueError("a username is 2-100 letters, digits or . _ - (no spaces)")
    return v


# --- auth ------------------------------------------------------------------------------------


class SignupIn(BaseModel):
    username: str
    password: str = Field(min_length=10, max_length=200)
    name: str = ""

    @field_validator("username")
    @classmethod
    def _login(cls, v: str) -> str:
        return check_login(v)


class LoginIn(BaseModel):
    username: str = Field(max_length=320)
    password: str


class UserOut(Orm):
    id: int
    username: str
    name: str
    is_admin: bool
    locale: str
    timezone: str
    currency: str
    settings: dict[str, Any]


# Settings the server reads; each must be a number (or null to clear it).
NUMERIC_SETTINGS = ("forecast_min_balance", "notify_min_amount")


class UserUpdate(BaseModel):
    name: str | None = None
    locale: str | None = None
    timezone: str | None = None
    currency: CurrencyCode | None = None
    settings: dict[str, Any] | None = None

    @field_validator("settings")
    @classmethod
    def _numbers(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        for key in NUMERIC_SETTINGS:
            if v and v.get(key) is not None:
                try:
                    n = Decimal(str(v[key]).replace(",", "."))
                except InvalidOperation:
                    n = Decimal("NaN")
                if not n.is_finite():
                    raise ValueError(f"{key} must be a number")
                v[key] = str(n)
        return v


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(default_factory=lambda: ["read"])
    expires_at: datetime | None = None


class TokenOut(Orm):
    id: int
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None


class TokenCreated(TokenOut):
    token: str


# --- accounts --------------------------------------------------------------------------------


def _check_iban(v: str | None) -> str | None:
    from tallied.domain.ledger import normalize_iban

    if v is None or not v.strip():
        return None
    iban = normalize_iban(v)
    if iban is None:
        raise ValueError("not a valid IBAN")
    return iban


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: AccountType = AccountType.ASSET
    role: AccountRole | None = None
    iban: str | None = None
    bic: str | None = None
    currency: CurrencyCode | None = None  # default: the user's main currency
    opening_balance: Decimal = Decimal(0)
    opening_date: date | None = None
    group: str | None = None
    color: str | None = None
    icon: str | None = None
    notes: str = ""
    include_in_net_worth: bool = True

    @field_validator("iban")
    @classmethod
    def _valid_iban(cls, v: str | None) -> str | None:
        return _check_iban(v)


class AccountUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    role: AccountRole | None = None
    iban: str | None = None
    bic: str | None = None
    currency: CurrencyCode | None = None
    opening_balance: Decimal | None = None
    opening_date: date | None = None
    active: bool | None = None
    group: str | None = None
    color: str | None = None
    icon: str | None = None
    notes: str | None = None
    include_in_net_worth: bool | None = None
    default_category_id: int | None = None
    aliases: list[str] | None = None

    @field_validator("iban")
    @classmethod
    def _valid_iban(cls, v: str | None) -> str | None:
        return _check_iban(v)


class AccountOut(Orm):
    id: int
    name: str
    type: AccountType
    role: AccountRole | None
    iban: str | None
    bic: str | None
    currency: str
    opening_balance: Decimal
    opening_date: date | None
    active: bool
    include_in_net_worth: bool
    group: str | None
    color: str | None
    icon: str | None
    notes: str
    default_category_id: int | None
    aliases: list[str]
    balance: Decimal | None = None
    # Set when the balance is the market value of a holdings snapshot from this date.
    valued_at: date | None = None


class AccountRef(Orm):
    id: int
    name: str
    type: AccountType
    iban: str | None = None


# --- categories, tags ------------------------------------------------------------------------


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = None
    color: str | None = None
    icon: str | None = None
    kind: str = "expense"


class CategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    parent_id: int | None = None
    color: str | None = None
    icon: str | None = None
    kind: str | None = None


class CategoryOut(Orm):
    id: int
    name: str
    parent_id: int | None
    color: str | None
    icon: str | None
    kind: str


class CategoryRef(Orm):
    id: int
    name: str
    color: str | None = None
    icon: str | None = None


class TagIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    color: str | None = None


class TagOut(Orm):
    id: int
    name: str
    color: str | None


# --- transactions ----------------------------------------------------------------------------


class SplitIn(BaseModel):
    date: dt.date
    amount: Decimal = Field(gt=0)
    description: str = ""
    source_id: int | None = None
    destination_id: int | None = None
    source_name: str | None = None
    destination_name: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    budget_id: int | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    foreign_amount: Decimal | None = None
    foreign_currency: str | None = None
    value_date: date | None = None
    pending: bool = False


class GroupIn(BaseModel):
    title: str | None = None
    splits: list[SplitIn] = Field(min_length=1)


class SplitUpdate(BaseModel):
    """Partial update of one part. Amount/date/accounts need write:transactions.

    Date, accounts and pending belong to the whole transaction and change on all its parts."""

    date: dt.date | None = None
    amount: Decimal | None = Field(None, gt=0)
    description: str | None = None
    source_id: int | None = None
    destination_id: int | None = None
    destination_name: str | None = None
    source_name: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    clear_category: bool = False
    budget_id: int | None = None
    tags: list[str] | None = None
    notes: str | None = None
    reviewed: bool | None = None
    pending: bool | None = None
    unlock: list[str] | None = None
    # The expense this money came back for; null removes the link.
    refund_of_id: int | None = None


class PartIn(BaseModel):
    """One part of a split. With `id`, an existing part (fields left out stay as they are)."""

    id: int | None = None
    amount: Decimal = Field(gt=0, max_digits=20, decimal_places=4)
    description: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    tags: list[str] | None = None
    notes: str | None = None


class PartsIn(BaseModel):
    parts: list[PartIn] = Field(min_length=1, max_length=50)


class RefundRef(Orm):
    """The other side of a refund link."""

    id: int
    date: dt.date
    amount: Decimal
    currency: str
    payee: str
    description: str


class LinkIn(BaseModel):
    other_id: int


class LinkedRef(Orm):
    """The other account's own booking of the same transfer."""

    id: int
    date: dt.date
    amount: Decimal
    currency: str
    account: str
    description: str


class OriginOut(Orm):
    """A connection or an imported file that lists the transaction."""

    kind: Literal["connection", "file"]
    source: str
    name: str | None
    at: datetime | None


class InAccountOut(Orm):
    account_id: int
    account: str
    currency: str
    # Null: no exchange rate, so the account's balance is without this booking.
    amount: Decimal | None
    group_total: Decimal | None


class ImportFileOut(BaseModel):
    """An imported file, to download at `GET /api/imports/{batch_id}/file`."""

    batch_id: int
    size: int


class RawOut(BaseModel):
    """One time a source listed the transaction."""

    origin: OriginOut
    pending: bool
    #: What the source sent, untouched: text, fields or rows. Null if it wasn't kept.
    original: Any
    #: What Tallied read from it.
    fields: dict[str, Any]
    #: The whole file it was in. Null for connections, or if the file wasn't kept.
    file: ImportFileOut | None = None


class SplitOut(Orm):
    id: int
    group_id: int
    # The whole transaction this is a part of (the same as this one when it isn't split).
    group_total: Decimal
    group_parts: int
    group_title: str | None
    order: int
    type: TransactionType
    date: dt.date
    value_date: date | None
    amount: Decimal
    currency: str
    foreign_amount: Decimal | None
    foreign_currency: str | None
    # What it counts for in each of its accounts that is in another currency than `currency`.
    in_accounts: list[InAccountOut]
    source: AccountRef
    destination: AccountRef
    description: str
    notes: str
    category_id: int | None
    category: CategoryRef | None = None
    budget_id: int | None
    subscription_id: int | None
    tags: list[TagOut]
    refund_of: RefundRef | None
    refunds: list[RefundRef]
    refunded: Decimal
    # The account this booking of a transfer belongs to; null: it counts for both.
    side: Literal["source", "destination"] | None
    linked: LinkedRef | None
    pending: bool
    reviewed: bool
    # Where the whole transaction came from; empty if entered by hand (or by an assistant).
    origins: list[OriginOut]
    counterparty_name: str | None
    counterparty_iban: str | None
    end_to_end_id: str | None
    mandate_id: str | None
    creditor_id: str | None
    provenance: dict[str, Any]
    extra: dict[str, Any]
    created_at: datetime


class GroupOut(Orm):
    id: int
    title: str | None
    created_by: str
    created_at: datetime
    splits: list[SplitOut]


class TransactionPage(BaseModel):
    items: list[SplitOut]
    total: int  # rows, i.e. parts
    transactions: int  # whole transactions
    # In `currency`: the one all matches are in, else the main one (at each day's exchange
    # rate, without the currencies in `unconverted`).
    sum_in: Decimal
    sum_out: Decimal
    currency: str
    unconverted: list[str]


class BulkUpdate(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    category_id: int | None = None
    category_name: str | None = None
    add_tags: list[str] = Field(default_factory=list)
    remove_tags: list[str] = Field(default_factory=list)
    reviewed: bool | None = None
    budget_id: int | None = None


# --- budgets, subscriptions, piggy banks -----------------------------------------------------


class BudgetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    period: str = Field("month", pattern="^(week|month|quarter|year)$")
    amount: Decimal = Field(gt=0)
    auto_budget: str = Field("reset", pattern="^(reset|rollover|none)$")
    category_ids: list[int] = Field(default_factory=list)
    color: str | None = None
    active: bool = True


class BudgetOut(Orm):
    id: int
    name: str
    period: str
    amount: Decimal
    currency: str
    auto_budget: str
    category_ids: list[int]
    color: str | None
    active: bool


class BudgetStatus(BaseModel):
    budget: BudgetOut
    period_start: date
    period_end: date
    available: Decimal
    spent: Decimal
    remaining: Decimal
    percent: float
    per_day_left: Decimal | None
    unconverted: list[str]


class SubscriptionIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    interval: str = Field("month", pattern="^(week|month|quarter|halfyear|year)$")
    amount_min: Decimal
    amount_max: Decimal
    next_date: date | None = None
    counterparty_id: int | None = None
    category_id: int | None = None
    notice_period_days: int | None = None
    contract_end: date | None = None
    notes: str = ""
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE


class SubscriptionUpdate(BaseModel):
    name: str | None = None
    interval: str | None = Field(None, pattern="^(week|month|quarter|halfyear|year)$")
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    next_date: date | None = None
    category_id: int | None = None
    notice_period_days: int | None = None
    contract_end: date | None = None
    notes: str | None = None
    status: SubscriptionStatus | None = None


class SubscriptionOut(Orm):
    id: int
    name: str
    status: SubscriptionStatus
    counterparty_id: int | None
    creditor_id: str | None
    mandate_id: str | None
    interval: str
    amount_min: Decimal
    amount_max: Decimal
    currency: str
    last_date: date | None
    next_date: date | None
    category_id: int | None
    notice_period_days: int | None
    contract_end: date | None
    notes: str
    evidence: dict[str, Any]
    monthly_cost: Decimal | None = None
    cancellation_deadline: date | None = None


class PiggyBankIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    target_amount: Decimal = Field(gt=0)
    saved_amount: Decimal = Decimal(0)
    target_date: date | None = None
    account_id: int | None = None
    color: str | None = None
    icon: str | None = None


class PiggyBankUpdate(BaseModel):
    name: str | None = None
    target_amount: Decimal | None = Field(None, gt=0)
    saved_amount: Decimal | None = None
    target_date: date | None = None
    account_id: int | None = None
    color: str | None = None
    icon: str | None = None


class PiggyBankOut(Orm):
    id: int
    name: str
    target_amount: Decimal
    saved_amount: Decimal
    target_date: date | None
    account_id: int | None
    color: str | None
    icon: str | None
    monthly_needed: Decimal | None = None


# --- rules -----------------------------------------------------------------------------------


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    group: str = "Default"
    order: int = 0
    active: bool = True
    strict: bool = True
    stop_processing: bool = False
    triggers: list[dict[str, Any]] = Field(min_length=1)
    actions: list[dict[str, Any]] = Field(min_length=1)


class RuleOut(Orm):
    id: int
    name: str
    group: str
    order: int
    active: bool
    strict: bool
    stop_processing: bool
    triggers: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    created_by: str
    hits: int


class RuleApply(BaseModel):
    query: str = ""
    dry_run: bool = True


class RulePreview(BaseModel):
    rule: RuleIn
    query: str = ""


class RuleSuggestion(BaseModel):
    account_id: int
    account_name: str
    payee: str
    count: int
    total: Decimal
    currency: str
    rule: RuleIn


class RuleChange(BaseModel):
    transaction_id: int
    description: str
    date: dt.date
    amount: Decimal
    category: str | None  # before the change
    changes: dict[str, Any]


# --- misc ------------------------------------------------------------------------------------


class EventOut(Orm):
    id: int
    type: str
    title: str
    body: str
    data: dict[str, Any]
    link: str | None
    created_at: datetime
    read_at: datetime | None


class ChannelIn(BaseModel):
    kind: str = Field(pattern="^(ntfy|webhook)$")
    name: str = Field(min_length=1, max_length=100)
    config: dict[str, Any]
    events: list[str] = Field(default_factory=list)
    enabled: bool = True

    @field_validator("config")
    @classmethod
    def _url(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not str(v.get("url", "")).startswith(("http://", "https://")):
            raise ValueError("config.url must be an http(s) URL")
        return v


class ChannelOut(Orm):
    id: int
    kind: str
    name: str
    config: dict[str, Any]
    events: list[str]
    enabled: bool


class AuditOut(Orm):
    id: int
    actor: str
    action: str
    object_type: str
    object_id: int | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    created_at: datetime


# --- holdings --------------------------------------------------------------------------------


class HoldingIn(BaseModel):
    name: str = Field("", max_length=200)
    isin: str = Field("", max_length=12)
    quantity: Decimal = Field(ge=0)
    market_value: Decimal = Field(ge=0)
    price: Decimal | None = None
    currency: str = Field("EUR", min_length=3, max_length=3)
    acquisition_price: Decimal | None = None


class HoldingsIn(BaseModel):
    valuation_date: date | None = None
    positions: list[HoldingIn] = Field(max_length=500)


class HoldingOut(Orm):
    id: int
    isin: str
    name: str
    quantity: Decimal
    price: Decimal | None
    market_value: Decimal
    currency: str
    acquisition_price: Decimal | None
    source: str


class HoldingsOut(BaseModel):
    account_id: int
    valuation_date: date | None
    total: Decimal
    positions: list[HoldingOut]
    history: list[dict[str, str]]
