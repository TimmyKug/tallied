"""FinTS: the read-only guard, and the sync/TAN flow against a fake bank."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from contextlib import contextmanager, nullcontext
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import fints.segments
import pytest
from fints.client import NeedTANResponse
from fints.segments.base import FinTS3Segment
from sqlalchemy import select

from tallied.importers.fints import guard
from tallied.importers.fints import sync as fsync

DATA = Path(__file__).parent / "data"


def _all_segment_classes():
    for mod in pkgutil.iter_modules(fints.segments.__path__):
        m = importlib.import_module(f"fints.segments.{mod.name}")
        for _, cls in inspect.getmembers(m, inspect.isclass):
            if issubclass(cls, FinTS3Segment) and cls.__name__[:2] in ("HK", "DK"):
                yield mod.name, cls


def test_guard_refuses_every_payment_segment():
    checked = 0
    for module, cls in _all_segment_classes():
        seg = cls()
        allowed = guard.segment_type(seg) in guard.ALLOWED_SEGMENTS
        if module in ("transfer", "debit"):
            assert not allowed, f"{cls.__name__} must not be allowed"
            with pytest.raises(guard.ForbiddenSegmentError):
                guard.check([seg])
            checked += 1
    assert checked >= 5


@pytest.mark.parametrize("name", guard.FORBIDDEN_EXAMPLES)
def test_guard_forbidden_examples(name):
    seg = SimpleNamespace(header=SimpleNamespace(type=name))
    with pytest.raises(guard.ForbiddenSegmentError):
        guard.check([seg])


def test_guard_installed_on_dialog_send():
    from fints.dialog import FinTSDialog
    from fints.segments.transfer import HKCCS1

    guard.install()
    guard.install()  # idempotent
    assert getattr(FinTSDialog.send, "_tallied_guard", False)
    dialog = FinTSDialog.__new__(FinTSDialog)
    with pytest.raises(guard.ForbiddenSegmentError):
        dialog.send(HKCCS1())


# --- fake bank ---------------------------------------------------------------------------------


class FakeTan(NeedTANResponse):
    def __init__(self, decoupled: bool = True):
        self.challenge = "Please confirm in your banking app"
        self.decoupled = decoupled
        self.challenge_matrix = None


class FakeBank:
    """Mimics the python-fints client surface Tallied uses."""

    def __init__(self, *, init_tan=False, approve_after=1):
        self.init_tan_response = FakeTan() if init_tan else None
        self.approve_after = approve_after
        self.polls = 0
        self.in_dialog = False

    def __enter__(self):
        self.in_dialog = True

    def __exit__(self, *exc):
        self.in_dialog = False

    def get_sepa_accounts(self):
        assert self.in_dialog
        return [
            SimpleNamespace(
                iban="DE89370400440532013000", bic="TESTDEFFXXX", accountnumber="0532013000"
            )
        ]

    def get_transactions_xml(self, account, start, end=None):
        return [(DATA / "camt052.xml").read_bytes()], []

    def get_balance(self, account):
        return SimpleNamespace(amount=SimpleNamespace(amount=Decimal("2412.51")))

    def pause_dialog(self):
        self.in_dialog = False
        return b"dialog-state"

    @contextmanager
    def resume_dialog(self, data):
        assert data == b"dialog-state"
        self.in_dialog = True
        yield self
        self.in_dialog = False

    def send_tan(self, challenge, tan):
        self.polls += 1
        if self.polls < self.approve_after:
            return FakeTan()
        return None

    def deconstruct(self, including_private=False):
        return b"client-state"


@pytest.fixture
def fints_on(db):
    fsync.set_product_id(db, "TESTPRODUCT1", user_id=None)
    db.commit()
    yield


def _connect(client):
    r = client.post(
        "/api/bank-connections",
        json={
            "name": "Testbank",
            "blz": "12345678",
            "server_url": "https://fints.example.org/",
            "login": "user1",
            "pin": "12345",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_fints_disabled_without_product_id(client):
    r = client.post(
        "/api/bank-connections",
        json={
            "name": "B",
            "blz": "12345678",
            "server_url": "https://x.example.org",
            "login": "u",
            "pin": "1",
        },
    )
    assert r.status_code == 503


def test_pin_is_encrypted_and_never_returned(client, fints_on, db):
    conn = _connect(client)
    assert "pin" not in conn and conn["has_pin"] is True
    from tallied.db.models import BankConnection

    row = db.get(BankConnection, conn["id"])
    assert b"12345" not in row.pin_encrypted


def test_tokens_cannot_touch_bank_connections(client, token_client, fints_on):
    conn = _connect(client)
    t = token_client("read", "write:transactions")
    assert t.post(f"/api/bank-connections/{conn['id']}/sync").status_code == 403
    assert t.get("/api/bank-connections").status_code == 200


def test_sync_without_tan(client, fints_on, monkeypatch):
    bank = FakeBank()
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    r = client.post(f"/api/bank-connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    [acct] = body["accounts"]
    assert acct["created"] is True and acct["imported"] == 4
    # Opening balance was aligned so Tallied matches the bank (pending excluded).
    assert acct["in_sync"] is True
    c = client.get("/api/bank-connections").json()[0]
    assert c["status"] == "ok" and c["sca_valid_until"]
    # Second sync: nothing new.
    again = client.post(f"/api/bank-connections/{conn['id']}/sync").json()
    assert again["stats"]["created"] == 0


def test_sync_with_decoupled_tan(client, fints_on, monkeypatch):
    bank = FakeBank(init_tan=True, approve_after=2)
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    r = client.post(f"/api/bank-connections/{conn['id']}/sync").json()
    assert r["status"] == "tan_required" and r["decoupled"] is True
    token = r["token"]
    # First poll: not approved yet.
    r2 = client.post(f"/api/bank-connections/{conn['id']}/tan", json={"token": token}).json()
    assert r2["status"] == "tan_required"
    # Second poll: approved, sync continues.
    r3 = client.post(f"/api/bank-connections/{conn['id']}/tan", json={"token": token}).json()
    assert r3["status"] == "ok"
    assert r3["accounts"][0]["imported"] == 4
    assert (
        client.post(f"/api/bank-connections/{conn['id']}/tan", json={"token": token}).status_code
        == 502
    )  # expired / used


class _Dialog:
    def __init__(self):
        self.paused = False


class PagedCamtBank(FakeBank):
    """Statements need approval, and the bank has a second page (note 3040).

    Like python-fints, the next page is fetched on the dialog the fetch started on.
    """

    def __init__(self):
        super().__init__(approve_after=1)
        self._standing_dialog = None
        self._touchdown_dialog = None

    def __enter__(self):
        super().__enter__()
        self._standing_dialog = _Dialog()

    def __exit__(self, *exc):
        super().__exit__(*exc)
        self._standing_dialog = None

    def get_transactions_xml(self, account, start, end=None):
        self._touchdown_dialog = self._standing_dialog
        return FakeTan()

    def pause_dialog(self):
        self._standing_dialog.paused = True
        return super().pause_dialog()

    @contextmanager
    def resume_dialog(self, data):
        self._standing_dialog = _Dialog()
        with super().resume_dialog(data):
            yield self
        self._standing_dialog = None

    def send_tan(self, challenge, tan):
        if self._touchdown_dialog.paused:
            raise RuntimeError("Cannot init() a paused dialog")
        return [(DATA / "camt052.xml").read_bytes()], []


def test_statement_pages_after_approval_use_the_resumed_dialog(client, fints_on, monkeypatch):
    bank = PagedCamtBank()
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    r = client.post(f"/api/bank-connections/{conn['id']}/sync").json()
    assert r["status"] == "tan_required"
    r2 = client.post(f"/api/bank-connections/{conn['id']}/tan", json={"token": r["token"]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["accounts"][0]["imported"] == 4


def test_pages_without_pending_entries(client, fints_on, monkeypatch):
    # python-fints adds None to the pending list for a page without pending entries.
    class NoPending(FakeBank):
        def get_transactions_xml(self, account, start, end=None):
            return [(DATA / "camt052.xml").read_bytes()], [None, None]

    monkeypatch.setattr(fsync, "make_client", lambda conn: NoPending())
    conn = _connect(client)
    r = client.post(f"/api/bank-connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    assert r.json()["accounts"][0]["imported"] == 4


def test_pending_payments_dated_after_today_are_asked_for(client, fints_on, monkeypatch, db):
    """Banks date weekend card payments on Monday: an end date of today would hide them."""

    class Weekend(FakeBank):
        def get_transactions_xml(self, account, start, end=None):
            assert end is None
            return super().get_transactions_xml(account, start)

    monkeypatch.setattr(fsync, "make_client", lambda conn: Weekend())
    conn = _connect(client)
    assert client.post(f"/api/bank-connections/{conn['id']}/sync").status_code == 200


def test_payments_dated_after_today_are_pending_until_then(client, fints_on, monkeypatch, db):
    """Some banks list next Monday's card payments among the booked ones."""
    from datetime import date, timedelta

    from tallied.db.models import Transaction

    monday = (date.today() + timedelta(days=3)).isoformat()
    later = date.today() + timedelta(days=5)
    camt = (DATA / "camt052.xml").read_text().replace("2026-03-14", monday).encode()

    class Early(FakeBank):
        def get_transactions_xml(self, account, start, end=None):
            return [camt], []

    class Clock(date):
        @classmethod
        def today(cls):
            return later

    monkeypatch.setattr(fsync, "make_client", lambda conn: Early())
    conn = _connect(client)

    def sync():
        r = client.post(f"/api/bank-connections/{conn['id']}/sync")
        assert r.status_code == 200, r.text
        db.expire_all()
        found = db.scalars(select(Transaction).where(Transaction.amount == Decimal("74.50"))).all()
        return r.json()["stats"]["created"], [(t.id, t.pending) for t in found]

    # As an earlier version did it: booked. The next sync corrects that same transaction.
    with monkeypatch.context() as m:
        m.setattr(fsync, "date", Clock)
        created, [(tx_id, pending)] = sync()
        assert created == 4 and not pending
    assert sync() == (0, [(tx_id, True)])
    assert sync() == (0, [(tx_id, True)])
    # Its day has come.
    monkeypatch.setattr(fsync, "date", Clock)
    assert sync() == (0, [(tx_id, False)])


def test_payments_dated_after_today_first_seen_pending(client, fints_on, monkeypatch, db):
    from datetime import date, timedelta

    from tallied.db.models import Transaction

    monday = (date.today() + timedelta(days=3)).isoformat()
    camt = (DATA / "camt052.xml").read_text().replace("2026-03-14", monday).encode()

    class Early(FakeBank):
        def get_transactions_xml(self, account, start, end=None):
            return [camt], []

    monkeypatch.setattr(fsync, "make_client", lambda conn: Early())
    conn = _connect(client)
    url = f"/api/bank-connections/{conn['id']}/sync"
    query = select(Transaction.id, Transaction.pending).where(
        Transaction.amount == Decimal("74.50")
    )
    client.post(url)
    [(tx_id, pending)] = db.execute(query).all()
    assert pending
    monkeypatch.setattr(
        fsync, "date", type("Later", (date,), {"today": lambda: date.fromisoformat(monday)})
    )
    client.post(url)
    db.expire_all()
    assert [tuple(r) for r in db.execute(query)] == [(tx_id, False)]


def _mt940(day: str, amount: str, name: str, *, pending: bool = False) -> bytes:
    head = ":34F:EUR0,\r\n" if pending else ":60F:C260301EUR100,00\r\n"
    foot = ":90D:1EUR25,50\r\n-" if pending else ":62F:C260301EUR90,00\r\n-"
    return (
        f"\r\n:20:STARTUMS\r\n:25:12345678/0532013000\r\n:28C:0\r\n{head}"
        f":61:{day}{day[2:]}D{amount}NMSCNONREF\r\n:86:105?00KARTENZAHLUNG?20{name}?32{name}\r\n"
        f"{foot}"
    ).encode("iso-8859-1")


@pytest.mark.parametrize("unreadable", [False, True])
def test_pending_payments_of_a_bank_without_camt(client, fints_on, monkeypatch, db, unreadable):
    from fints.exceptions import FinTSUnsupportedOperation

    from tallied.db.models import Transaction
    from tallied.importers.fints.client import TalliedFinTSClient

    sent = []

    class Mt940Bank(FakeBank):
        get_transactions_mt940 = TalliedFinTSClient.get_transactions_mt940

        def get_transactions_xml(self, account, start, end=None):
            raise FinTSUnsupportedOperation("no camt")

        def _get_dialog(self):
            return nullcontext()

        def _find_highest_supported_command(self, *commands):
            return commands[-1]

        def _fetch_with_touchdowns(self, dialog, command, processor, kind):
            sent.append(command(None))
            waiting = _mt940("260330", "25,50", "Shop B", pending=True)
            if unreadable:
                waiting = b":61:garbage"
            return processor(
                [
                    SimpleNamespace(
                        statement_booked=_mt940("260301", "10,00", "Shop A"),
                        statement_pending=None,
                    ),
                    SimpleNamespace(statement_booked=b"", statement_pending=waiting),
                ]
            )

        def get_sepa_accounts(self):
            from fints.models import SEPAAccount

            return [
                SEPAAccount("DE89370400440532013000", "TESTDEFFXXX", "0532013000", "", "12345678")
            ]

    monkeypatch.setattr(fsync, "make_client", lambda conn: Mt940Bank())
    conn = _connect(client)
    r = client.post(f"/api/bank-connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    assert sent[0].date_start and sent[0].date_end is None
    from tallied.db.models import RawRecord

    originals = [r.payload["original"] for r in db.scalars(select(RawRecord))]
    assert originals[0]["list"] == "booked" and ":61:260301" in originals[0]["mt940"]
    assert unreadable or originals[1]["list"] == "pending"
    rows = db.execute(select(Transaction.amount, Transaction.pending)).all()
    expected = [(Decimal("10.00"), False)] + ([] if unreadable else [(Decimal("25.50"), True)])
    assert sorted(tuple(r) for r in rows) == expected


def test_python_fints_still_pages_on_the_remembered_dialog():
    # The workaround in submit_tan relies on these internals; if they change, revisit it.
    from fints.client import FinTS3Client

    source = inspect.getsource(FinTS3Client._continue_fetch_with_touchdowns)
    assert "self._touchdown_dialog" in source
    assert "_standing_dialog" in inspect.getsource(FinTS3Client.resume_dialog)


def test_unattended_sync_records_tan_required(client, fints_on, monkeypatch, db):
    bank = FakeBank(init_tan=True)
    monkeypatch.setattr(fsync, "make_client", lambda conn: bank)
    conn = _connect(client)
    assert fsync.sync_connection(db, conn["id"], interactive=False) is None
    db.commit()
    c = client.get("/api/bank-connections").json()[0]
    assert c["status"] == "tan_required"
    events = client.get("/api/events").json()
    assert events[0]["type"] == "bank.tan_required"
    # The worker doesn't retry until the user has approved.
    assert fsync.sync_connection(db, conn["id"], interactive=False) is None


def test_failed_sync_emits_event(client, fints_on, monkeypatch, db):
    class Broken(FakeBank):
        def get_sepa_accounts(self):
            raise RuntimeError("9800 Dialog abgebrochen")

    monkeypatch.setattr(fsync, "make_client", lambda conn: Broken())
    conn = _connect(client)
    fsync.sync_connection(db, conn["id"], interactive=False)
    db.commit()
    c = client.get("/api/bank-connections").json()[0]
    assert c["status"] == "error" and "ended the dialog" in c["status_message"]
    assert client.get("/api/events").json()[0]["type"] == "bank.sync_failed"


class FakeBankWithDepot(FakeBank):
    def get_information(self):
        from fints.client import FinTSOperations

        return {
            "accounts": [
                {
                    "iban": None,
                    "account_number": "7700123456",
                    "subaccount_number": None,
                    "bank_identifier": SimpleNamespace(bank_code="12345678"),
                    "product_name": "Depot",
                    "currency": "EUR",
                    "supported_operations": {FinTSOperations.GET_HOLDINGS: True},
                },
                {
                    "iban": "DE89370400440532013000",
                    "account_number": "0532013000",
                    "bank_identifier": SimpleNamespace(bank_code="12345678"),
                    "supported_operations": {FinTSOperations.GET_HOLDINGS: False},
                },
            ]
        }

    def get_holdings(self, account):
        from datetime import date

        from fints.models import Holding

        assert account.accountnumber == "7700123456" and account.bic == "TESTDEFFXXX"
        return [
            Holding(
                "IE00B4L5Y983", "ISHSIII-CORE MSCI WORLD", Decimal("98.50"), "EUR",
                date(2026, 12, 4), Decimal("12.5"), Decimal("1231.25"), Decimal("80.10"),
            ),
            Holding(
                "DE0001102580", "BUNDESREP.DT.ANL.V.22/32", Decimal("91.20"), "%",
                date(2026, 12, 4), Decimal("1000"), Decimal("912.00"), None,
            ),
        ]  # fmt: skip


def test_sync_stores_depot_holdings(client, fints_on, monkeypatch):
    monkeypatch.setattr(fsync, "make_client", lambda conn: FakeBankWithDepot())
    conn = _connect(client)
    body = client.post(f"/api/bank-connections/{conn['id']}/sync").json()
    depot = next(a for a in body["accounts"] if a.get("holdings"))
    assert depot["holdings"] == 2 and depot["created"] is True
    h = client.get(f"/api/accounts/{depot['account_id']}/holdings").json()
    assert h["valuation_date"] == "2026-12-04"
    assert Decimal(h["total"]) == Decimal("2143.25")
    assert [p["isin"] for p in h["positions"]] == ["IE00B4L5Y983", "DE0001102580"]
    acct = client.get(f"/api/accounts/{depot['account_id']}").json()
    assert acct["role"] == "depot" and Decimal(acct["balance"]) == Decimal("2143.25")
    assert acct["valued_at"] == "2026-12-04"
    # A second sync replaces that day's snapshot instead of adding to it.
    client.post(f"/api/bank-connections/{conn['id']}/sync")
    h = client.get(f"/api/accounts/{depot['account_id']}/holdings").json()
    assert len(h["positions"]) == 2 and len(h["history"]) == 1


def test_bank_refusal_reason_reaches_the_user():
    """python-fints hides the bank's replies to its setup messages; we surface them."""
    from types import SimpleNamespace

    from fints.segments.dialog import HIRMG2

    class Msg:
        def __init__(self, responses):
            self.responses = responses

        def find_segments(self, cls):
            if cls is HIRMG2:
                return [SimpleNamespace(responses=self.responses)]
            return []

    class Client:
        def process_response_message(self, dialog, message, internal_send=True):
            return None

        def fetch_tan_mechanisms(self):
            self.process_response_message(
                None,
                Msg(
                    [
                        SimpleNamespace(code="9800", text="Dialog abgebrochen"),
                        SimpleNamespace(code="9078", text="Produkt nicht zugelassen"),
                        SimpleNamespace(code="0010", text="Nachricht entgegengenommen"),
                    ]
                ),
            )
            raise ValueError("Could not find system_id")

    c = Client()
    fsync._record_bank_messages(c)
    with pytest.raises(ValueError) as exc:
        c.fetch_tan_mechanisms()
    text = fsync._explain(exc.value, c)
    assert "9078 Produkt nicht zugelassen" in text
    assert "0010" not in text  # only warnings and errors
    assert text.startswith("The bank refused Tallied's FinTS product ID")
    assert "system_id" not in text  # library jargon stays in the log


def test_product_id_set_in_the_app(client, token_client, db):
    """The first account (an admin) enters the product ID in the app; that enables bank sync."""
    assert client.get("/api/meta").json()["fints_enabled"] is False
    assert client.get("/api/fints/product-id").json() == {"set": False, "hint": None, "length": 0}

    bad = client.put("/api/fints/product-id", json={"product_id": "not valid!"})
    assert bad.status_code == 422

    # Pasted with spaces (as printed on the registration letter): stored without them.
    r = client.put("/api/fints/product-id", json={"product_id": " ABCDEF0123 456789ABCDEF012 "})
    assert r.status_code == 200, r.text
    assert r.json() == {"set": True, "hint": "…F012", "length": 25}
    assert client.get("/api/meta").json()["fints_enabled"] is True
    assert fsync.product_id(db) == "ABCDEF0123456789ABCDEF012"
    # Stored encrypted, never in plain text.
    from tallied.db.models import AppSetting

    row = db.get(AppSetting, fsync.PRODUCT_ID_KEY)
    assert b"ABCDEF0123" not in row.secret

    # Removing it turns bank sync off again.
    client.put("/api/fints/product-id", json={"product_id": ""})
    db.expire_all()
    assert fsync.product_id(db) is None
    assert client.get("/api/meta").json()["fints_enabled"] is False

    # Tokens can't touch it.
    t = token_client("read", "write:annotations", "write:rules")
    assert t.put("/api/fints/product-id", json={"product_id": "ABCDEFGH1234"}).status_code == 403


def test_unregistered_product_is_explained():
    text = fsync._explain(ValueError("9078 Software nicht als FinTS-Produkt registriert"))
    assert "product ID" in text and "9078" in text


def test_adding_the_same_login_again_reuses_the_connection(client, fints_on, db):
    from tallied.db.models import BankConnection

    first = _connect(client)
    # Copies left behind by earlier attempts that never synced.
    for _ in range(3):
        db.add(
            BankConnection(
                user_id=first_user_id(db),
                name="Testbank",
                blz="12345678",
                server_url="https://fints.example.org/",
                login="user1",
                account_map={},
            )
        )
    db.commit()
    again = _connect(client)
    assert again["id"] == first["id"]
    assert [c["id"] for c in client.get("/api/bank-connections").json()] == [first["id"]]


def first_user_id(db):
    from sqlalchemy import select

    from tallied.db.models import User

    return db.scalar(select(User.id).order_by(User.id))


def test_remove_connection(client, fints_on):
    conn = _connect(client)
    assert client.delete(f"/api/bank-connections/{conn['id']}").status_code == 204
    assert client.get("/api/bank-connections").json() == []


class _MechClient:
    """Stand-in for python-fints' client: knows TAN methods only after fetching them."""

    def __init__(self, *args, from_data=None, **kwargs):
        self.known = {"946": object()} if from_data else {}
        self.fetched = 0
        self.selected = None
        self.selected_tan_medium = None

    def process_response_message(self, dialog, message, internal_send=True):
        return None

    def get_tan_mechanisms(self):
        return self.known

    def fetch_tan_mechanisms(self):
        self.fetched += 1
        self.known = {"946": object(), "942": object()}

    def set_tan_mechanism(self, mechanism):
        self.selected = mechanism


def test_choosing_a_tan_method_keeps_the_banks_parameters(client, fints_on, db, monkeypatch):
    """Choosing SecureGo (946) used to drop the saved client state, so the next step looked
    the method up in an empty list and failed with KeyError '946'."""
    import tallied.importers.fints.client
    from tallied.db.models import BankConnection

    monkeypatch.setattr(tallied.importers.fints.client, "TalliedFinTSClient", _MechClient)
    conn = _connect(client)
    row = db.get(BankConnection, conn["id"])
    row.client_state = fsync._box().encrypt(b"state")
    db.commit()
    r = client.patch(f"/api/bank-connections/{conn['id']}", json={"tan_mechanism": "946"})
    assert r.status_code == 200, r.text
    db.refresh(row)
    assert row.client_state is not None
    c = fsync.make_client(row)
    assert c.selected == "946" and c.fetched == 0


def test_tan_method_without_saved_state_fetches_the_banks_parameters_first(
    client, fints_on, db, monkeypatch
):
    import tallied.importers.fints.client
    from tallied.db.models import BankConnection

    monkeypatch.setattr(tallied.importers.fints.client, "TalliedFinTSClient", _MechClient)
    conn = _connect(client)
    row = db.get(BankConnection, conn["id"])
    row.tan_mechanism, row.client_state = "946", None
    db.commit()
    c = fsync.make_client(row)
    assert c.fetched == 1 and c.selected == "946"
    row.tan_mechanism = "999999"  # not offered (any more)
    with pytest.raises(fsync.FintsError, match="no longer offers"):
        fsync.make_client(row)


def test_bank_notes_alone_dont_hide_our_own_error():
    """Only 3xxx (warnings, notes such as "approve in the app" or "more entries follow"):
    the bank didn't refuse, so the error is ours and has to be shown."""
    from types import SimpleNamespace

    c = SimpleNamespace(
        tallied_bank_messages=[
            ("3956", "Starke Kundenauthentifizierung noch ausstehend."),
            ("3040", "Es liegen noch weitere Umsätze vor"),
        ]
    )
    text = fsync._explain(KeyError("946"), c)
    assert text.startswith("Sync failed in Tallied: '946'"), text
    assert "3040" in text and "refused" not in text


def test_our_own_error_says_where_it_happened():
    c = SimpleNamespace(tallied_bank_messages=[("3040", "Es liegen noch weitere Umsätze vor")])
    try:
        None[:2]  # type: ignore[index]
    except TypeError as e:
        text = fsync._explain(e, c)
    assert "(at test_fints.py:" in text, text
