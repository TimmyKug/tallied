"""All database tables.

Bookkeeping follows Firefly III: every split moves a positive amount *from* a source
account *to* a destination account. Your own money lives in asset/liability accounts;
counterparties (shops, employers) are expense/revenue accounts, created automatically.

Every user-owned row carries `user_id`; queries always filter by it.
"""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tallied.db import Base
from tallied.domain.origins import Origin, origin

if TYPE_CHECKING:
    from tallied.domain.ledger import InAccount

MONEY = Numeric(20, 4)
JSONType = JSON().with_variant(JSONB(), "postgresql")


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(cls, native_enum=False, length=32, values_callable=lambda e: [m.value for m in e])


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# --- users and auth ------------------------------------------------------------------------


class User(Timestamped, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str | None] = mapped_column(String(200))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    locale: Mapped[str] = mapped_column(String(16), default="en")
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Berlin")
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(300), default="")

    user: Mapped[User] = relationship()


class ApiToken(Base):
    """Personal access tokens, e.g. for an assistant. Scopes limit what they may do."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    scopes: Mapped[list[str]] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship()


class OAuthCode(Base):
    """One-time login code of an assistant the user just approved (valid for a minute)."""

    __tablename__ = "oauth_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client_id: Mapped[str] = mapped_column(String(500))
    client_name: Mapped[str] = mapped_column(String(100))
    redirect_uri: Mapped[str] = mapped_column(String(1000))
    scopes: Mapped[list[str]] = mapped_column(JSONType)
    resource: Mapped[str] = mapped_column(String(500))
    challenge: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grant_id: Mapped[int | None] = mapped_column(
        ForeignKey("oauth_grants.id", ondelete="SET NULL"), index=True
    )


class OAuthGrant(Base):
    """An assistant connected through the MCP login, with what the user lets it do."""

    __tablename__ = "oauth_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[str] = mapped_column(String(500))
    client_name: Mapped[str] = mapped_column(String(100))
    scopes: Mapped[list[str]] = mapped_column(JSONType)
    # The MCP server's address at the time; access ends if it changes.
    resource: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OAuthToken(Base):
    """Access and refresh tokens of a connected assistant. A replaced refresh token stays until
    it expires, to notice when it is used again."""

    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    grant_id: Mapped[int] = mapped_column(
        ForeignKey("oauth_grants.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # access | refresh
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- accounts ------------------------------------------------------------------------------


class AccountType(enum.StrEnum):
    ASSET = "asset"
    LIABILITY = "liability"
    EXPENSE = "expense"
    REVENUE = "revenue"
    CASH = "cash"


OWN_ACCOUNT_TYPES = (AccountType.ASSET, AccountType.LIABILITY, AccountType.CASH)


class AccountRole(enum.StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    DEPOT = "depot"
    LOAN = "loan"
    CASH_WALLET = "cash_wallet"
    OTHER = "other"


class Account(Timestamped, Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "type", "name", name="uq_account_name"),
        Index("ix_accounts_user_iban", "user_id", "iban"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[AccountType] = mapped_column(_enum(AccountType))
    role: Mapped[AccountRole | None] = mapped_column(_enum(AccountRole))
    name: Mapped[str] = mapped_column(String(200))
    iban: Mapped[str | None] = mapped_column(String(34))
    bic: Mapped[str | None] = mapped_column(String(11))
    account_number: Mapped[str | None] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    opening_balance: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    opening_date: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    include_in_net_worth: Mapped[bool] = mapped_column(Boolean, default=True)
    group: Mapped[str | None] = mapped_column(String(100))
    color: Mapped[str | None] = mapped_column(String(16))
    icon: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str] = mapped_column(Text, default="")
    # For expense/revenue accounts: default category for new transactions with this payee.
    default_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    # Alternative spellings that map to this counterparty ("REWE SAGT DANKE 1234").
    aliases: Mapped[list[str]] = mapped_column(JSONType, default=list)


# --- categories, tags ----------------------------------------------------------------------


class Category(Timestamped, Base):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("user_id", "parent_id", "name", name="uq_category_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    color: Mapped[str | None] = mapped_column(String(16))
    icon: Mapped[str | None] = mapped_column(String(64))
    # "expense", "income" or "both": used for reports and the classifier.
    kind: Mapped[str] = mapped_column(String(16), default="expense")


class Tag(Timestamped, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_tag_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    color: Mapped[str | None] = mapped_column(String(16))


transaction_tags = Table(
    "transaction_tags",
    Base.metadata,
    Column("transaction_id", ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


# --- transactions --------------------------------------------------------------------------


class TransactionType(enum.StrEnum):
    WITHDRAWAL = "withdrawal"
    DEPOSIT = "deposit"
    TRANSFER = "transfer"
    OPENING = "opening"
    RECONCILIATION = "reconciliation"


class TransactionGroup(Timestamped, Base):
    """The real transaction, as the bank booked it. Holds one or more parts (splits).

    The parts always add up to the booked amount and share its date, accounts and currency;
    they only divide it into categories, tags and notes."""

    __tablename__ = "transaction_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Description of the whole transaction once it is split (parts have their own).
    title: Mapped[str | None] = mapped_column(Text)
    # Who created it: "user", "import:<importer>", "recurring", "assistant".
    created_by: Mapped[str] = mapped_column(String(64), default="user")
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL")
    )

    splits: Mapped[list[Transaction]] = relationship(
        back_populates="group", cascade="all, delete-orphan", order_by="Transaction.order"
    )

    @property
    def origins(self) -> list[Origin]:
        raws = sorted((r for s in self.splits for r in s.raw_records), key=lambda r: r.id)
        found: dict[tuple[str, str | None], Origin] = {}
        for r in raws:
            o = origin(r.source, r.batch.filename if r.batch else None, r.received_at)
            found.setdefault((o.source, o.name), o)
        if not found and self.created_by.startswith("import:"):  # its records are gone
            return [origin(self.created_by.removeprefix("import:"), None, self.created_at)]
        return list(found.values())


class Transaction(Timestamped, Base):
    """One split: `amount` moves from `source` to `destination` on `date`."""

    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_tx_user_date", "user_id", "date"),
        Index("ix_tx_source", "source_id", "date"),
        Index("ix_tx_destination", "destination_id", "date"),
        Index("ix_tx_external", "user_id", "external_id"),
        Index("ix_tx_group", "group_id"),
        Index("ix_tx_refund_of", "refund_of_id"),
        Index("ix_tx_linked", "linked_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("transaction_groups.id", ondelete="CASCADE"))
    order: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[TransactionType] = mapped_column(_enum(TransactionType))
    date: Mapped[date] = mapped_column(Date)
    value_date: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    foreign_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    foreign_currency: Mapped[str | None] = mapped_column(String(3))
    source_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    destination_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    description: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    budget_id: Mapped[int | None] = mapped_column(ForeignKey("budgets.id", ondelete="SET NULL"))
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    # Money that came back for an expense (a friend paying their share, a returned order):
    # this deposit then isn't income, it lowers what the expense counts as spent.
    refund_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL")
    )
    # A transfer that both accounts' statements list is two bookings, one per account, linked
    # to each other. `side` is the account a booking belongs to ("source" or "destination")
    # and the only one whose balance it changes; NULL: the one record of the transfer there
    # is (cash withdrawn, entered by hand), which counts for both accounts.
    side: Mapped[str | None] = mapped_column(String(16))
    linked_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL")
    )
    pending: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Bank identifiers, used for deduplication and subscription detection.
    external_id: Mapped[str | None] = mapped_column(String(200))
    end_to_end_id: Mapped[str | None] = mapped_column(String(64))
    mandate_id: Mapped[str | None] = mapped_column(String(64))
    creditor_id: Mapped[str | None] = mapped_column(String(64))
    counterparty_iban: Mapped[str | None] = mapped_column(String(34))
    counterparty_name: Mapped[str | None] = mapped_column(String(300))
    # Field-level provenance: {"category_id": {"by": "rule:12", "locked": false}, ...}.
    # A field the user set is locked; automation never overwrites it.
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    # Free-form extra data from the importer (purpose code, raw booking text...).
    extra: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)

    group: Mapped[TransactionGroup] = relationship(back_populates="splits")
    source: Mapped[Account] = relationship(foreign_keys=[source_id])
    destination: Mapped[Account] = relationship(foreign_keys=[destination_id])
    category: Mapped[Category | None] = relationship()
    tags: Mapped[list[Tag]] = relationship(secondary=transaction_tags)
    refund_of: Mapped[Transaction | None] = relationship(
        foreign_keys=[refund_of_id], remote_side=[id], back_populates="refunds"
    )
    refunds: Mapped[list[Transaction]] = relationship(
        foreign_keys=[refund_of_id],
        back_populates="refund_of",
        passive_deletes=True,
        order_by="Transaction.date",
    )
    linked: Mapped[Transaction | None] = relationship(
        foreign_keys=[linked_id], remote_side=[id], viewonly=True
    )
    raw_records: Mapped[list[RawRecord]] = relationship(viewonly=True, order_by="RawRecord.id")

    @property
    def origins(self) -> list[Origin]:
        """The connections and files that list the whole transaction, oldest first."""
        return self.group.origins

    @property
    def group_total(self) -> Decimal:
        """What the whole transaction moved."""
        return sum((Decimal(s.amount) for s in self.group.splits), Decimal(0))

    @property
    def group_parts(self) -> int:
        return len(self.group.splits)

    @property
    def in_accounts(self) -> list[InAccount]:
        """Its value in its accounts' currencies, where that isn't the one it was booked in."""
        from tallied.domain.ledger import in_accounts

        return in_accounts(self)

    @property
    def group_title(self) -> str | None:
        return self.group.title

    @property
    def refunded(self) -> Decimal:
        return sum((Decimal(r.amount) for r in self.refunds), Decimal(0))

    @property
    def own_account(self) -> Account:
        """The account whose booking this is; a transfer's only record: the paying one."""
        if self.side == "destination" or self.source.type not in OWN_ACCOUNT_TYPES:
            return self.destination
        return self.source

    @property
    def account(self) -> str:
        return self.own_account.name

    @property
    def payee(self) -> str:
        own = self.source.type in OWN_ACCOUNT_TYPES
        return (self.destination if own else self.source).name


# --- budgets, subscriptions, goals ---------------------------------------------------------


class Budget(Timestamped, Base):
    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_budget_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    period: Mapped[str] = mapped_column(String(16), default="month")  # week|month|quarter|year
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    # "reset" (fixed per period), "rollover" (leftovers carry over), "none".
    auto_budget: Mapped[str] = mapped_column(String(16), default="reset")
    # Categories counted against this budget (in addition to explicitly assigned splits).
    category_ids: Mapped[list[int]] = mapped_column(JSONType, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    color: Mapped[str | None] = mapped_column(String(16))


class SubscriptionStatus(enum.StrEnum):
    DETECTED = "detected"
    ACTIVE = "active"
    CANCELLED = "cancelled"
    DISMISSED = "dismissed"


class Subscription(Timestamped, Base):
    """A recurring payment (Firefly: bill), detected or entered by hand."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[SubscriptionStatus] = mapped_column(_enum(SubscriptionStatus))
    counterparty_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    creditor_id: Mapped[str | None] = mapped_column(String(64))
    mandate_id: Mapped[str | None] = mapped_column(String(64))
    interval: Mapped[str] = mapped_column(String(16))  # week|month|quarter|halfyear|year
    amount_min: Mapped[Decimal] = mapped_column(MONEY)
    amount_max: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    last_date: Mapped[date | None] = mapped_column(Date)
    next_date: Mapped[date | None] = mapped_column(Date)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    notice_period_days: Mapped[int | None] = mapped_column(Integer)
    contract_end: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")
    # Detection evidence: number of payments, average, last amounts.
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)


class PiggyBank(Timestamped, Base):
    __tablename__ = "piggy_banks"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    target_amount: Mapped[Decimal] = mapped_column(MONEY)
    saved_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    target_date: Mapped[date | None] = mapped_column(Date)
    color: Mapped[str | None] = mapped_column(String(16))
    icon: Mapped[str | None] = mapped_column(String(64))


class Holding(Base):
    """One security in a depot on one valuation date (a snapshot, not a ledger entry).

    A depot account with holdings is valued at the market value of its latest snapshot
    instead of its ledger balance (see ``ledger.values``).
    """

    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint("account_id", "valuation_date", "isin", "name", name="uq_holding"),
        Index("ix_holdings_account_date", "account_id", "valuation_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    valuation_date: Mapped[date] = mapped_column(Date)
    isin: Mapped[str] = mapped_column(String(12), default="")
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    market_value: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    acquisition_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    # "fints" or "manual"
    source: Mapped[str] = mapped_column(String(16), default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- rules ---------------------------------------------------------------------------------


class Rule(Timestamped, Base):
    """IF triggers THEN actions. See tallied.automation.rules for the vocabulary."""

    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    group: Mapped[str] = mapped_column(String(100), default="Default")
    order: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    strict: Mapped[bool] = mapped_column(Boolean, default=True)  # all triggers vs any
    stop_processing: Mapped[bool] = mapped_column(Boolean, default=False)
    triggers: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    created_by: Mapped[str] = mapped_column(String(64), default="user")
    hits: Mapped[int] = mapped_column(Integer, default=0)


# --- imports and bank connections ----------------------------------------------------------


class ImportFile(Base):
    """A file the user imported, byte for byte, so it can be downloaded again. The same file
    imported twice, or into several accounts, is kept once; each import has its own name for
    it (`ImportBatch.filename`)."""

    __tablename__ = "import_files"
    __table_args__ = (UniqueConstraint("user_id", "sha256", name="uq_import_file_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # only read to download
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    importer: Mapped[str] = mapped_column(String(32))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    filename: Mapped[str | None] = mapped_column(String(300))
    # None for connections, sharing links and imports from before files were kept.
    file_id: Mapped[int | None] = mapped_column(ForeignKey("import_files.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="running")
    stats: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)

    file: Mapped[ImportFile | None] = relationship(viewonly=True)


class RawRecord(Base):
    """One entry as the source listed it: what Tallied read, and under `original` what the
    source sent. Append-only, so imports can be replayed; only a missing `original` is added
    later (records from before Tallied kept it)."""

    __tablename__ = "raw_records"
    __table_args__ = (UniqueConstraint("user_id", "content_hash", name="uq_raw_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL")
    )
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), index=True
    )

    batch: Mapped[ImportBatch | None] = relationship(viewonly=True)


class ImportProfile(Timestamped, Base):
    """Saved CSV column mapping for one bank/export format."""

    __tablename__ = "import_profiles"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_import_profile_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict[str, Any]] = mapped_column(JSONType)


class BankConnection(Timestamped, Base):
    """A FinTS login. The PIN is encrypted with the instance's secret key."""

    __tablename__ = "bank_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    blz: Mapped[str] = mapped_column(String(8))
    server_url: Mapped[str] = mapped_column(String(300))
    login: Mapped[str] = mapped_column(String(100))
    customer_id: Mapped[str | None] = mapped_column(String(100))
    pin_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    tan_mechanism: Mapped[str | None] = mapped_column(String(16))
    tan_medium: Mapped[str | None] = mapped_column(String(100))
    # Opaque python-fints client state (system ID, BPD/UPD), encrypted.
    client_state: Mapped[bytes | None] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(32), default="new")
    status_message: Mapped[str | None] = mapped_column(Text)
    sca_valid_until: Mapped[date | None] = mapped_column(Date)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # IBAN → Tallied account ID.
    account_map: Mapped[dict[str, int]] = mapped_column(JSONType, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class BrokerConnection(Timestamped, Base):
    """A login at a broker without FinTS (today: Trade Republic, through pytr).

    The PIN and the web session's cookies are encrypted with the instance's secret key.
    """

    __tablename__ = "broker_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="traderepublic")
    name: Mapped[str] = mapped_column(String(200))
    login: Mapped[str] = mapped_column(String(100))  # phone number
    pin_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    session_state: Mapped[bytes | None] = mapped_column(LargeBinary)
    # new | ok | error | login_required
    status: Mapped[str] = mapped_column(String(32), default="new")
    status_message: Mapped[str | None] = mapped_column(Text)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "cash" / "depot" → Tallied account ID.
    account_map: Mapped[dict[str, int]] = mapped_column(JSONType, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class OpenBankingConnection(Timestamped, Base):
    """A PSD2 consent at a bank through an account-information service (today: Enable
    Banking), for banks without FinTS. The session ID is encrypted with the instance's
    secret key; the application's own key is an :class:`AppSetting`."""

    __tablename__ = "open_banking_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="enablebanking")
    name: Mapped[str] = mapped_column(String(200))
    # The bank as the provider names it: name + two-letter country.
    aspsp_name: Mapped[str] = mapped_column(String(200))
    aspsp_country: Mapped[str] = mapped_column(String(2))
    psu_type: Mapped[str] = mapped_column(String(16), default="personal")
    session_state: Mapped[bytes | None] = mapped_column(LargeBinary)
    # The session's accounts as the bank listed them at consent (uid, hash, IBAN, name,
    # currency): the provider shows some of this only once.
    session_accounts: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SHA-256 of the state sent with the bank redirect, while a consent is under way.
    auth_state: Mapped[str | None] = mapped_column(String(64), index=True)
    auth_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # new | ok | error | auth_required
    status: Mapped[str] = mapped_column(String(32), default="new")
    status_message: Mapped[str | None] = mapped_column(Text)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Account identification hash (stable across consents) → Tallied account ID, or null to
    # ignore that account.
    account_map: Mapped[dict[str, int | None]] = mapped_column(JSONType, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


# --- notifications, webhooks, audit --------------------------------------------------------


class NotificationChannel(Timestamped, Base):
    __tablename__ = "notification_channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # ntfy | webhook
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict[str, Any]] = mapped_column(JSONType)
    # Event types delivered to this channel; empty = all.
    events: Mapped[list[str]] = mapped_column(JSONType, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Event(Base):
    """Something happened (new transaction, price change...). Delivered to channels."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    link: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """Every change, by whom (user, rule, assistant, import), with before/after values."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_object", "object_type", "object_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(32))
    object_type: Mapped[str] = mapped_column(String(32))
    object_id: Mapped[int | None] = mapped_column(Integer)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExchangeRate(Base):
    """One day's exchange rates for the whole instance: {"USD": "1.0689", ...}, per euro."""

    __tablename__ = "exchange_rates"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    rates: Mapped[dict[str, str]] = mapped_column(JSONType)


class AppSetting(Base):
    """Instance-wide settings made in the app (e.g. the FinTS product ID). Secrets are
    encrypted with the instance's secret key, like bank PINs."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Job(Base):
    """Background job queue (worker picks jobs with SELECT ... FOR UPDATE SKIP LOCKED)."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_pending", "status", "run_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Deduplication key: only one pending job per key ("sync:3").
    unique_key: Mapped[str | None] = mapped_column(String(100))
