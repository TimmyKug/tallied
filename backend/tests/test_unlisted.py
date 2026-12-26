"""Pending bookings that a connection stops listing without ever booking them."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from tallied.db.models import Account, AuditLog, RawRecord, Transaction
from tallied.importers import unlisted
from tallied.importers.base import Entry
from tallied.importers.pipeline import import_entries

TODAY = date(2026, 6, 20)


@pytest.fixture
def clock(monkeypatch):
    class Clock(date):
        now = TODAY

        @classmethod
        def today(cls):
            return cls.now

    monkeypatch.setattr(unlisted, "date", Clock)
    return Clock


def _entry(amount="-80.00", day=TODAY, pending=True, name="Example Hotel", **kw):
    return Entry(
        booking_date=day,
        amount=Decimal(amount),
        counterparty_name=name,
        purpose=name,
        pending=pending,
        **kw,
    )


@pytest.fixture
def sync(db, checking, clock):
    account = db.get(Account, checking["id"])

    def run(*entries, days=0, since=TODAY - timedelta(days=10), source="enablebanking"):
        clock.now += timedelta(days=days)
        _batch, stats = import_entries(
            db, account.user_id, account, list(entries), source=source, complete_since=since
        )
        db.commit()
        return stats

    return run


def _all(db):
    db.expire_all()
    return db.scalars(select(Transaction).order_by(Transaction.id)).all()


def test_a_released_deposit_is_cleared_after_a_few_days(db, sync):
    sync(_entry())
    assert sync().pending_removed == 0
    assert sync(days=2).pending_removed == 0
    assert len(_all(db)) == 1
    assert sync(days=1).pending_removed == 1
    assert _all(db) == []
    log = db.scalar(select(AuditLog).where(AuditLog.action == "delete"))
    assert log.actor == "import:enablebanking"
    assert Decimal(log.before["splits"][0]["amount"]) == 80
    # The bank lists it again after all: it's back.
    assert sync(_entry()).created == 1


def test_listed_again_starts_the_wait_over(db, sync):
    sync(_entry())
    sync()
    sync(_entry(), days=2)
    assert unlisted.UNLISTED not in _all(db)[0].extra
    assert sync(days=2).pending_removed == 0
    assert sync(days=3).pending_removed == 1


def test_booked_late_or_at_another_amount(db, sync):
    # Gone over the weekend, then booked: still the same transaction.
    sync(_entry())
    [tx] = _all(db)
    sync()
    booked = _entry(day=TODAY + timedelta(days=3), pending=False, bank_reference="b1")
    assert sync(booked, days=2).pending_replaced == 1
    assert [(t.id, t.pending) for t in _all(db)] == [(tx.id, False)]
    # Booked with a tip under a new reference: only the booked one stays.
    sync(booked, _entry("-20.00", bank_reference="p2", name="Example Diner"))
    tip = _entry("-23.00", pending=False, bank_reference="b2", name="Example Diner")
    sync(booked, tip)
    assert sync(booked, tip, days=3).pending_removed == 1
    assert [t.amount for t in _all(db)] == [Decimal("80.00"), Decimal("23.00")]


def test_only_a_complete_fetch_that_covers_the_day_counts(db, sync):
    sync(_entry())
    for since in (None, TODAY + timedelta(days=1)):
        sync(since=since)
        assert sync(since=since, days=5).pending_removed == 0
    # Nor does another connection's.
    sync(source="fints-camt")
    assert sync(source="fints-camt", days=5).pending_removed == 0
    assert unlisted.UNLISTED not in _all(db)[0].extra


def test_bookings_from_hand_or_a_file_stay(client, checking, db, sync):
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": TODAY.isoformat(),
                    "amount": "5",
                    "source_id": checking["id"],
                    "destination_name": "Kiosk",
                    "pending": True,
                }
            ]
        },
    )
    assert r.status_code in (200, 201), r.text
    sync(_entry(), source="camt", since=None)
    sync()
    assert sync(days=5).pending_removed == 0
    assert len(_all(db)) == 2


def test_the_users_notes_and_links_keep_it_but_a_category_does_not(client, db, sync):
    sync(_entry("-1.00"), _entry("-2.00"), _entry("-3.00"))
    noted, categorised, refunded = _all(db)
    patch = client.patch(f"/api/transactions/{noted.id}", json={"notes": "ask the hotel"})
    assert patch.status_code == 200, patch.text
    patch = client.patch(f"/api/transactions/{categorised.id}", json={"category_name": "Travel"})
    assert patch.status_code == 200, patch.text
    back = _entry("1.50", pending=False, name="Friend", bank_reference="r")
    sync(_entry("-1.00"), _entry("-2.00"), _entry("-3.00"), back)
    refund = _all(db)[-1]
    refund.refund_of_id = refunded.id
    db.commit()
    sync(back)
    assert sync(back, days=3).pending_removed == 1
    assert {t.id for t in _all(db)} == {noted.id, refunded.id, refund.id}


def test_the_other_side_of_a_transfer_stays_and_counts_for_both(client, checking, db, sync):
    from tallied.automation import transfers

    sync(_entry())
    out = _all(db)[0]
    savings = client.post(
        "/api/accounts", json={"name": "Second", "type": "asset", "role": "savings"}
    ).json()
    account = db.get(Account, savings["id"])
    arrived = _entry("80.00", pending=False, name="Me", bank_reference="s1")
    import_entries(db, account.user_id, account, [arrived], source="fints-camt")
    into = next(t for t in _all(db) if t.id != out.id)
    transfers.link(db, _all(db)[0], into, by="rule:1")
    for t in (out, into):
        t.provenance = {}  # as if linked automatically
    db.commit()
    sync()
    assert sync(days=3).pending_removed == 1
    [left] = _all(db)
    assert left.id == into.id and left.side is None and left.linked_id is None


def test_equal_payments_the_one_no_longer_pending_is_booked(db, sync):
    first, second = _entry(day=TODAY - timedelta(days=1)), _entry()
    sync(second, first)
    ids = {t.date: t.id for t in _all(db)}
    sync(second, _entry(pending=False, bank_reference="b"))
    assert {t.id: t.pending for t in _all(db)} == {
        ids[first.booking_date]: False,
        ids[second.booking_date]: True,
    }


def test_fetch_reaches_back_to_old_pending_bookings(db, sync, checking):
    account = db.get(Account, checking["id"])
    start = TODAY - timedelta(days=10)
    assert unlisted.fetch_start(db, account, "enablebanking", start) == start
    old = TODAY - timedelta(days=40)
    sync(_entry(day=old))
    assert unlisted.fetch_start(db, account, "enablebanking", start) == old
    assert unlisted.fetch_start(db, account, "fints", start) == start
    sync(_entry("-9.00", day=TODAY - timedelta(days=200)))
    limit = TODAY - unlisted.LOOKBACK
    assert unlisted.fetch_start(db, account, "enablebanking", start) == limit


def test_reaching_back_does_not_restore_deleted_bookings(client, db, checking):
    account = db.get(Account, checking["id"])
    old = _entry(day=TODAY - timedelta(days=40), pending=False)
    import_entries(db, account.user_id, account, [old], source="enablebanking")
    db.commit()
    [tx] = _all(db)
    assert client.delete(f"/api/transactions/{tx.id}").status_code == 204
    settled = TODAY - timedelta(days=10)
    import_entries(
        db, account.user_id, account, [old], source="enablebanking", settled_before=settled
    )
    assert _all(db) == [] and db.scalar(select(RawRecord.id)) is not None


def test_a_waiting_payment_the_bank_dates_today_every_day_stays_one(db, sync):
    """Seen from a bank over FinTS: money sent the day before, still pending, dated today."""
    sync(_entry("50.00", name="Friend"))
    [tx] = _all(db)
    tx.notes = "for dinner"
    db.commit()
    for n in (1, 2):
        again = _entry("50.00", name="Friend", day=TODAY + timedelta(days=n))
        assert sync(again, days=1).created == 0
        assert [(t.id, t.date, t.pending) for t in _all(db)] == [
            (tx.id, TODAY + timedelta(days=n), True)
        ]
    booked = _entry("50.00", name="Friend", day=TODAY + timedelta(days=3), pending=False)
    assert sync(booked, days=1).created == 0
    [left] = _all(db)
    assert (left.id, left.pending, left.notes) == (tx.id, False, "for dinner")


def test_copies_made_before_are_joined(db, sync):
    # Taken for booked, and without knowing that the fetch was complete: a copy a day.
    for n in range(3):
        sync(
            _entry("50.00", name="Friend", day=TODAY + timedelta(days=n), pending=False), since=None
        )
    assert len(_all(db)) == 3
    now = _entry("50.00", name="Friend", day=TODAY + timedelta(days=3))
    assert sync(now, days=3).created == 0
    [left] = _all(db)
    assert left.pending and left.date == now.booking_date
    assert sync(now).created == 0 and len(_all(db)) == 1


def test_equal_payments_on_two_days_stay_two(db, sync):
    first = _entry("-3.00", name="Bakery", pending=False)
    second = _entry("-3.00", name="Bakery", day=TODAY + timedelta(days=1), pending=False)
    sync(first)
    assert sync(first, second, days=1).created == 1
    # The first is booked while an equal second one starts waiting.
    a = _entry("-4.00", name="Kiosk")
    sync(first, second, a)
    b = _entry("-4.00", name="Kiosk", day=TODAY + timedelta(days=1))
    booked = _entry("-4.00", name="Kiosk", pending=False, bank_reference="k1")
    sync(first, second, b, booked)
    kiosk = [(t.date, t.pending) for t in _all(db) if t.amount == 4]
    assert sorted(kiosk) == [(TODAY, False), (TODAY + timedelta(days=1), True)]


def test_a_payment_taken_for_booked_becomes_pending(db, sync):
    sync(_entry(pending=False))
    assert sync(_entry()).created == 0
    assert [t.pending for t in _all(db)] == [True]
    # But not when an equal one is booked next to it.
    assert sync(_entry(), _entry(pending=False)).created == 0
    assert sync(_entry(), _entry(pending=False)).created == 0
