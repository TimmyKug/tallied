"""Synthetic demo data: a believable year and a bit of personal finances.

`tallied demo` creates the user demo (password "demo-password") with accounts,
salary, rent, groceries, subscriptions, savings transfers, budgets and a rule. Everything is
made up; names and IBANs are fictional or official test numbers. Useful for trying Tallied,
screenshots and frontend development.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.automation import transfers
from tallied.automation.pipeline import process_new
from tallied.automation.subscriptions import detect_and_store
from tallied.db.models import (
    Account,
    AccountRole,
    AccountType,
    Budget,
    Category,
    ImportBatch,
    PiggyBank,
    RawRecord,
    Rule,
    SubscriptionStatus,
    User,
)
from tallied.domain import ledger
from tallied.domain.defaults import seed_user
from tallied.domain.ledger import SplitSpec
from tallied.security import hash_password

DEMO_USER = "demo"
DEMO_PASSWORD = "demo-password"

GROCERS = ["Corner Grocer", "FreshMarkt", "Biohof Lindenweg", "City Supermarket"]
RESTAURANTS = ["Trattoria Sole", "Pho 99", "Burger Brothers", "Café Morgenrot", "Sushi Kaze"]
SHOPS = ["Bookworm Books", "Urban Outfit", "TechCorner", "Home & Garden Center"]
TRANSPORT = ["City Transit", "Fuel Station Nord", "Bike Repair Kiez"]


def _money(x: float) -> Decimal:
    return Decimal(str(round(x, 2)))


def _months_back(today: date, n: int) -> date:
    y, m = divmod(today.year * 12 + today.month - 1 - n, 12)
    return date(y, m + 1, 1)


def _demo_holdings(db: Session, depot: Account, start: date, today: date, rnd: random.Random):
    """Month-end snapshots of a small ETF depot with a gentle random walk."""
    from tallied.domain.holdings import Position, replace_snapshot

    world, em, gold = 82.0, 31.0, 61.0
    d, n = start, 0
    while d <= today:
        world *= 1 + rnd.gauss(0.007, 0.03)
        em *= 1 + rnd.gauss(0.004, 0.045)
        gold *= 1 + rnd.gauss(0.005, 0.025)
        units = 70 + 2 * n
        positions = [
            Position("Global Equity ETF", Decimal(units), _money(world * units), "IE00B4L5Y983",
                     _money(world), acquisition_price=Decimal("78.40")),
            Position("Emerging Markets ETF", Decimal(60), _money(em * 60), "IE00BKM4GZ66",
                     _money(em), acquisition_price=Decimal("29.10")),
            Position("Physical Gold ETC", Decimal(12), _money(gold * 12), "DE000A0S9GB0",
                     _money(gold), acquisition_price=Decimal("52.75")),
        ]  # fmt: skip
        replace_snapshot(db, depot, positions, d, source="manual")
        n += 1
        d = min(_months_back(d, -1), today) if d < today else today + timedelta(days=1)


def create_demo(db: Session, months: int = 14, seed: int = 7) -> User:
    rnd = random.Random(seed)
    if db.scalar(select(User).where(User.username == DEMO_USER)):
        raise SystemExit(f"{DEMO_USER} exists already")
    user = User(
        username=DEMO_USER,
        name="Demo",
        password_hash=hash_password(DEMO_PASSWORD),
        is_admin=False,
        settings={},
    )
    db.add(user)
    db.flush()
    seed_user(db, user)
    uid = user.id
    today = date.today()
    start = _months_back(today, months - 1)

    checking = Account(
        user_id=uid,
        type=AccountType.ASSET,
        role=AccountRole.CHECKING,
        name="Everyday",
        iban="DE89370400440532013000",
        color="#5eead4",
        opening_balance=Decimal("1840.00"),
        opening_date=start - timedelta(days=1),
    )
    savings = Account(
        user_id=uid,
        type=AccountType.ASSET,
        role=AccountRole.SAVINGS,
        name="Rainy Day",
        iban="DE02120300000000202051",
        color="#a78bfa",
        opening_balance=Decimal("6200.00"),
        opening_date=start - timedelta(days=1),
    )
    card = Account(
        user_id=uid,
        type=AccountType.LIABILITY,
        role=AccountRole.CREDIT_CARD,
        name="Travel Card",
        color="#fbbf24",
        opening_date=start - timedelta(days=1),
    )
    wallet = Account(
        user_id=uid,
        type=AccountType.CASH,
        role=AccountRole.CASH_WALLET,
        name="Wallet",
        color="#94a3b8",
        opening_balance=Decimal("60"),
    )
    depot = Account(
        user_id=uid,
        type=AccountType.ASSET,
        role=AccountRole.DEPOT,
        name="Depot",
        color="#34d399",
        opening_balance=Decimal("8000"),
        opening_date=start - timedelta(days=1),
    )
    db.add_all([checking, savings, card, wallet, depot])
    db.flush()
    _demo_holdings(db, depot, start, today, rnd)

    specs: list[SplitSpec] = []

    def out(
        d: date,
        amount: Decimal,
        payee: str,
        cat: str,
        desc: str = "",
        acct: Account = checking,
        **kw,
    ) -> None:
        if d <= today:
            specs.append(
                SplitSpec(
                    date=d,
                    amount=amount,
                    source_id=acct.id,
                    destination_name=payee,
                    category_name=cat,
                    description=desc or payee,
                    **kw,
                )
            )

    def inc(d: date, amount: Decimal, payer: str, cat: str, desc: str) -> None:
        if d <= today:
            specs.append(
                SplitSpec(
                    date=d,
                    amount=amount,
                    destination_id=checking.id,
                    source_name=payer,
                    category_name=cat,
                    description=desc,
                )
            )

    # A holiday on the card (paid off with the card bill like everything else).
    hol = _months_back(today, 4) + timedelta(days=11)
    out(hol, Decimal("486.20"), "Alpine Lodge", "Leisure / Travel", "Hotel", acct=card)
    out(
        hol + timedelta(days=2),
        Decimal("74.00"),
        "Bergbahn",
        "Leisure / Travel",
        "Tickets",
        acct=card,
    )

    d = start
    month_i = 0
    while d <= today:
        y, m = d.year, d.month
        salary = Decimal("3180.00") if month_i < 8 else Decimal("3345.00")
        inc(
            date(y, m, 1) - timedelta(days=2) if month_i else date(y, m, 1),
            salary,
            "Example Employer GmbH",
            "Income / Salary",
            f"Gehalt {d:%m/%Y}",
        )
        out(
            date(y, m, 1),
            Decimal("1090.00"),
            "Lindenhof Hausverwaltung",
            "Housing / Rent",
            "Miete inkl. NK",
            mandate_id="RENT-001",
            creditor_id="DE00ZZZ00000000001",
        )
        out(
            date(y, m, 3),
            Decimal("12.99"),
            "Streamflix",
            "Subscriptions / Streaming",
            "Streamflix Abo",
            mandate_id="SF-77",
            creditor_id="NL00ZZZ999999990000",
        )
        out(
            date(y, m, 5),
            Decimal("9.99"),
            "Tunewave Music",
            "Subscriptions / Streaming",
            "Tunewave Premium",
            mandate_id="TW-1",
            creditor_id="SE00ZZZ00000000002",
        )
        out(
            date(y, m, 8),
            Decimal("34.90") if month_i < 6 else Decimal("39.90"),
            "Pulse Gym",
            "Health / Sport",
            "Mitgliedsbeitrag",
            mandate_id="GYM-42",
            creditor_id="DE98ZZZ09999999999",
        )
        out(
            date(y, m, 15),
            Decimal("62.00"),
            "Stadtwerke Energie",
            "Housing / Utilities",
            "Abschlag Strom",
            mandate_id="SW-9",
            creditor_id="DE00ZZZ00000000003",
        )
        out(
            date(y, m, 20),
            Decimal("19.99"),
            "Funkwelle Mobile",
            "Housing / Internet & phone",
            "Mobilfunk",
            mandate_id="FM-3",
            creditor_id="DE00ZZZ00000000004",
        )
        if date(y, m, 28) <= today:
            specs.append(
                SplitSpec(
                    date=date(y, m, 28),
                    amount=Decimal("400.00"),
                    source_id=checking.id,
                    destination_id=savings.id,
                    description="Sparrate",
                )
            )
        if m == 3:
            out(
                date(y, m, 12),
                Decimal("89.00"),
                "Haftpflicht Direkt",
                "Insurance",
                "Jahresbeitrag",
                mandate_id="HD-1",
                creditor_id="DE00ZZZ00000000005",
            )
        # Variable spending.
        for _ in range(rnd.randint(7, 10)):
            day = date(y, m, rnd.randint(1, 28))
            out(day, _money(rnd.uniform(14, 95)), rnd.choice(GROCERS), "Groceries", "Kartenzahlung")
        for _ in range(rnd.randint(2, 5)):
            out(
                date(y, m, rnd.randint(1, 28)),
                _money(rnd.uniform(12, 68)),
                rnd.choice(RESTAURANTS),
                "Eating out / Restaurants",
                "Kartenzahlung",
            )
        for _ in range(rnd.randint(1, 3)):
            out(
                date(y, m, rnd.randint(1, 28)),
                _money(rnd.uniform(15, 180)),
                rnd.choice(SHOPS),
                "Shopping",
                "Kartenzahlung",
                acct=card if rnd.random() < 0.4 else checking,
            )
        for _ in range(rnd.randint(2, 4)):
            out(
                date(y, m, rnd.randint(1, 28)),
                _money(rnd.uniform(3, 55)),
                rnd.choice(TRANSPORT),
                "Transport / Public transport",
                "Kartenzahlung",
            )
        if rnd.random() < 0.5:
            out(
                date(y, m, rnd.randint(1, 28)),
                _money(rnd.uniform(4, 25)),
                "Kiosk am Eck",
                "Eating out / Takeaway",
                "Bar",
                acct=wallet,
            )
        if date(y, m, 10) <= today:
            specs.append(
                SplitSpec(
                    date=date(y, m, 10),
                    amount=Decimal("100.00"),
                    source_id=checking.id,
                    destination_id=wallet.id,
                    description="Bargeldabhebung",
                )
            )
        # Pay off last month's card spending.
        prev = _months_back(date(y, m, 1), 1)
        bill = sum(
            (
                sp.amount
                for sp in specs
                if sp.source_id == card.id
                and (sp.date.year, sp.date.month) == (prev.year, prev.month)
            ),
            Decimal(0),
        )
        if month_i and bill and date(y, m, 25) <= today:
            specs.append(
                SplitSpec(
                    date=date(y, m, 25),
                    amount=bill,
                    source_id=checking.id,
                    destination_id=card.id,
                    description="Kreditkartenabrechnung",
                )
            )
        d = _months_back(d, -1)
        month_i += 1

    # A refund for some texture.
    inc(
        _months_back(today, 2) + timedelta(days=6),
        Decimal("38.50"),
        "Urban Outfit",
        "Income / Refunds",
        "Erstattung Retoure",
    )

    txs = []
    # What the other bank's statement says about a transfer, a day later; cash has none.
    theirs: dict[int | None, str] = {
        savings.id: "Gutschrift Sparrate",
        card.id: "Zahlung erhalten, danke",
    }
    # The bank account is synced, the card comes from a file, and cash is entered by hand.
    feeds = {
        a.id: ImportBatch(
            user_id=uid, importer=source, account_id=a.id, filename=name, status="done"
        )
        for a, source, name in (
            (checking, "enablebanking", f"Example Bank {start}–{today}"),
            (savings, "csv", "rainy-day.csv"),
            (card, "csv", "travel-card.csv"),
        )
    }
    db.add_all(feeds.values())
    db.flush()
    for spec in sorted(specs, key=lambda s: s.date):
        sides = (spec.source_id, spec.destination_id)
        batches = [b for account_id, b in feeds.items() if account_id in sides]
        g = ledger.create_group(
            db,
            uid,
            [spec],
            created_by=f"import:{batches[0].importer}" if batches else "user",
            import_batch_id=batches[0].id if batches else None,
        )
        txs.extend(g.splits)
        for b in batches:
            into = b.account_id == spec.destination_id and spec.source_id is not None
            day = min(spec.date + timedelta(days=1), today) if into else spec.date
            db.add(
                RawRecord(
                    user_id=uid,
                    batch_id=b.id,
                    account_id=b.account_id,
                    source=b.importer,
                    content_hash=f"demo-{b.id}-{g.id}",
                    payload={
                        "booking_date": day.isoformat(),
                        **({"purpose": theirs[b.account_id]} if into else {}),
                    },
                    transaction_id=g.splits[0].id,
                )
            )
        transfers.separate(db, g.splits[0])
    # Leave the newest few uncategorised so the inbox has something in it.
    for tx in txs[-4:]:
        if tx.type.value == "withdrawal" and "Groceries" not in (tx.description or ""):
            tx.category_id = None

    cats = {c.name: c.id for c in db.scalars(select(Category).where(Category.user_id == uid))}
    db.add_all(
        [
            Budget(
                user_id=uid,
                name="Groceries",
                amount=Decimal("450"),
                color="#5eead4",
                category_ids=[cats["Groceries"]],
            ),
            Budget(
                user_id=uid,
                name="Eating out",
                amount=Decimal("160"),
                color="#f472b6",
                category_ids=[cats["Restaurants"]],
            ),
            Budget(
                user_id=uid,
                name="Fun money",
                amount=Decimal("250"),
                color="#fbbf24",
                auto_budget="rollover",
                category_ids=[cats["Shopping"], cats["Travel"]],
            ),
            PiggyBank(
                user_id=uid,
                name="Summer holiday",
                target_amount=Decimal("1800"),
                saved_amount=Decimal("640"),
                target_date=_months_back(today, -7),
                color="#38bdf8",
            ),
            PiggyBank(
                user_id=uid,
                name="Emergency fund",
                target_amount=Decimal("5000"),
                saved_amount=Decimal("3150"),
                color="#a78bfa",
            ),
        ]
    )
    db.add(
        Rule(
            user_id=uid,
            name="Kiosk is snacks",
            triggers=[{"field": "payee", "op": "contains", "value": "kiosk"}],
            actions=[{"type": "set_category", "value": "Eating out / Takeaway"}],
        )
    )
    db.flush()
    process_new(db, uid, [], notify=False)
    # Confirm most detected subscriptions, as a user would; leave two in the inbox.
    for sub in detect_and_store(db, uid, today):
        if sub.name not in ("Pulse Gym", "Tunewave Music"):
            sub.status = SubscriptionStatus.ACTIVE
    db.commit()
    return user
