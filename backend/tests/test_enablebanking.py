"""Enable Banking: the read-only guard, request signing, the consent and sync flow against a
fake Enable Banking API, and how its transactions become bookings. All data is synthetic."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from tallied.db.models import (
    Account,
    AppSetting,
    Event,
    ExchangeRate,
    OpenBankingConnection,
    Transaction,
)
from tallied.importers.enablebanking import client as ebclient
from tallied.importers.enablebanking import guard
from tallied.importers.enablebanking import sync as ebsync

APP_ID = "0b3f8a52-1c3e-4c7d-9f00-000000000001"
IBAN = "LT121000011101001000"  # the official example IBAN for Lithuania


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEY = _key()
PEM = KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()


# --- guard and signing ------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), guard.FORBIDDEN_EXAMPLES)
def test_guard_refuses_payments_and_writes(method, path):
    with pytest.raises(guard.ForbiddenRequestError):
        guard.check(method, f"https://api.enablebanking.com{path}")


def test_guard_allows_the_reads_only_on_the_real_host():
    for method, url in [
        ("GET", "/aspsps"),
        ("GET", "/application"),
        ("POST", "/auth"),
        ("POST", "/sessions"),
        ("GET", "/sessions/abc-123"),
        ("DELETE", "/sessions/abc-123"),
        ("GET", "/accounts/abc-123/transactions"),
        ("GET", "/accounts/abc-123/balances"),
        ("GET", "/accounts/abc-123/details"),
    ]:
        guard.check(method, f"https://api.enablebanking.com{url}")
    for url in (
        "http://api.enablebanking.com/aspsps",
        "https://evil.example.org/aspsps",
        "https://api.enablebanking.com:8443/aspsps",
    ):
        with pytest.raises(guard.ForbiddenRequestError):
            guard.check("GET", url)


def test_the_client_never_sends_a_payment():
    sent = []
    transport = httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, json={}))
    with (
        ebclient.Client(APP_ID, PEM, transport=transport) as c,
        pytest.raises(guard.ForbiddenRequestError),
    ):
        c._request("POST", "/payments", json={"amount": "1.00"})
    assert sent == []


def test_requests_are_signed_with_the_application_key():
    token = ebclient.make_jwt(APP_ID, PEM)
    assert jwt.get_unverified_header(token)["kid"] == APP_ID
    claims = jwt.decode(
        token, KEY.public_key(), algorithms=["RS256"], audience="api.enablebanking.com"
    )
    assert claims["iss"] == "enablebanking.com"
    assert 0 < claims["exp"] - claims["iat"] <= 86400


# --- mapping ----------------------------------------------------------------------------------


def _tx(**kw):
    base = {
        "transaction_amount": {"amount": "12.50", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "status": "BOOK",
        "booking_date": "2026-11-02",
        "value_date": "2026-11-02",
        "entry_reference": "r1",
        "creditor": {"name": "Corner Bakery"},
        "remittance_information": ["Card payment"],
        "merchant_category_code": "5462",
    }
    base.update(kw)
    return base


def test_transactions_become_signed_entries():
    entries = ebsync.entries_from_transactions(
        [
            _tx(),
            _tx(
                entry_reference="r2",
                credit_debit_indicator="CRDT",
                transaction_amount={"amount": "1500.00", "currency": "EUR"},
                debtor={"name": "Example Employer GmbH"},
                debtor_account={"iban": "DE89 3704 0044 0532 0130 00"},
                remittance_information=["Salary", "November"],
            ),
            _tx(entry_reference="r3", status="PDNG", booking_date=None),
            _tx(entry_reference="r4", status="CNCL"),
            _tx(entry_reference="r5", status="RJCT"),
            # Banks that send signed amounts and no indicator.
            _tx(
                entry_reference="r6",
                credit_debit_indicator=None,
                transaction_amount={"amount": "-3.00", "currency": "EUR"},
            ),
        ]
    )
    assert [e.bank_reference for e in entries] == ["eb:r1", "eb:r2", "eb:r3", "eb:r6"]
    card, salary, pending, signed = entries
    assert card.amount == Decimal("-12.50")
    assert card.counterparty_name == "Corner Bakery"
    assert card.extra == {"mcc": "5462"}
    assert salary.amount == Decimal("1500.00")
    assert salary.counterparty_name == "Example Employer GmbH"
    assert salary.counterparty_iban == "DE89370400440532013000"
    assert salary.purpose == "Salary November"
    assert pending.pending and pending.booking_date == date(2026, 11, 2)
    assert signed.amount == Decimal("-3.00")


def test_balance_prefers_the_booked_one():
    assert ebsync.pick_balance(
        [
            {"balance_type": "ITAV", "balance_amount": {"amount": "90.00"}},
            {"balance_type": "CLBD", "balance_amount": {"amount": "100.00"}},
        ],
        "EUR",
    ) == Decimal("100.00")
    assert ebsync.pick_balance(
        [{"balance_type": "XYZ", "balance_amount": {"amount": "5", "currency": "XXX"}}], "EUR"
    ) == Decimal("5")
    assert ebsync.pick_balance([], "EUR") is None
    dollars = {"balance_type": "CLBD", "balance_amount": {"amount": "7", "currency": "USD"}}
    euros = {"balance_type": "ITAV", "balance_amount": {"amount": "3", "currency": "EUR"}}
    assert ebsync.pick_balance([dollars, euros], "EUR") == Decimal("3")
    assert ebsync.pick_balance([dollars], "EUR") is None


def test_psu_headers_all_or_nothing():
    headers = {"user-agent": "Browser/1.0", "accept-language": "de"}
    assert ebsync.psu_headers(headers, "192.0.2.1", ["Psu-Ip-Address", "Psu-User-Agent"]) == {
        "Psu-Ip-Address": "192.0.2.1",
        "Psu-User-Agent": "Browser/1.0",
    }
    # The bank wants one Tallied can't give (no Referer): then none at all.
    assert ebsync.psu_headers(headers, "192.0.2.1", ["psu-ip-address", "psu-referer"]) == {}
    # Unknown requirements: the address and the browser.
    assert set(ebsync.psu_headers(headers, "192.0.2.1", None)) == {
        "Psu-Ip-Address",
        "Psu-User-Agent",
    }


def test_consent_length_follows_the_bank_with_a_cap():
    assert ebsync._consent_length({"maximum_consent_validity": 7776000}) < timedelta(days=90)
    assert ebsync._consent_length({"maximum_consent_validity": 99999999}) < timedelta(days=181)
    assert ebsync._consent_length(None) > timedelta(days=89)


# --- the flow against a fake Enable Banking ----------------------------------------------------


class FakeEnableBanking:
    """Enough of Enable Banking's API for the flow: one bank, one session, two accounts in
    two currencies that share an IBAN (like Revolut)."""

    def __init__(self):
        self.state: str | None = None
        self.redirect: str | None = None
        self.sessions_deleted: list[str] = []
        self.psu_seen: list[dict[str, str]] = []
        self.fail: dict[str, tuple[int, str]] = {}
        self.linked = True  # accounts linked to the restricted application
        self.readable = True  # accounts come with the uid needed to fetch their data
        self.eur = [
            _tx(entry_reference="e1", booking_date="2026-10-01"),
            _tx(
                entry_reference="e2",
                credit_debit_indicator="CRDT",
                transaction_amount={"amount": "200.00", "currency": "EUR"},
                debtor={"name": "Top-up"},
                booking_date="2026-10-03",
            ),
            _tx(
                entry_reference="e3",
                status="PDNG",
                booking_date=None,
                transaction_date="2026-12-01",
                value_date=None,
                transaction_amount={"amount": "30.00", "currency": "EUR"},
                creditor={"name": "Online Shop"},
                remittance_information=["Order 42"],
            ),
        ]
        self.usd = [
            _tx(
                entry_reference="u1",
                transaction_amount={"amount": "20.00", "currency": "USD"},
                creditor={"name": "Example Diner"},
                booking_date="2026-10-05",
            )
        ]
        self.balances = {"acc-eur": "157.50", "acc-usd": "80.00"}

    usd_code: str | None = "USD"  # what the bank says the dollar account is in

    def handle(self, request: httpx.Request) -> httpx.Response:
        token = request.headers["authorization"].removeprefix("Bearer ")
        jwt.decode(token, KEY.public_key(), algorithms=["RS256"], audience="api.enablebanking.com")
        path = request.url.path
        for prefix, (status, code) in self.fail.items():
            if path.startswith(prefix):
                return httpx.Response(status, json={"error": code, "message": code})
        if path == "/application":
            return httpx.Response(
                200,
                json={
                    "name": "My Tallied",
                    "environment": "PRODUCTION",
                    "active": True,
                    "redirect_urls": [ebsync.redirect_url()],
                },
            )
        if path == "/aspsps":
            return httpx.Response(
                200,
                json={
                    "aspsps": [
                        {
                            "name": "Revolut",
                            "country": "LT",
                            "psu_types": ["personal", "business"],
                            "maximum_consent_validity": 15552000,
                            "required_psu_headers": ["psu-ip-address", "psu-user-agent"],
                        },
                        {"name": "Another Bank", "country": "LT"},
                    ]
                },
            )
        if path == "/auth" and request.method == "POST":
            body = json.loads(request.content)
            assert body["aspsp"] == {"name": "Revolut", "country": "LT"}
            until = datetime.fromisoformat(body["access"]["valid_until"])
            assert timedelta(days=170) < until - datetime.now(UTC) < timedelta(days=181)
            self.state, self.redirect = body["state"], body["redirect_url"]
            return httpx.Response(
                200, json={"url": "https://bank.example/consent?x=1", "authorization_id": "a1"}
            )
        if path == "/sessions" and request.method == "POST":
            if json.loads(request.content)["code"] != "good-code":
                return httpx.Response(422, json={"error": "WRONG_REQUEST_PARAMETERS"})
            if not self.linked:
                return httpx.Response(200, json={"session_id": "sess-0", "accounts": []})
            if not self.readable:
                account = {"uid": None, "identification_hash": "hash-eur", "currency": "EUR"}
                return httpx.Response(200, json={"session_id": "sess-0", "accounts": [account]})
            return httpx.Response(
                200,
                json={
                    "session_id": "sess-1",
                    "access": {"valid_until": "2027-06-01T00:00:00+00:00"},
                    "accounts": [
                        {
                            "uid": "acc-eur",
                            "identification_hash": "hash-eur",
                            "account_id": {"iban": IBAN},
                            "currency": "EUR",
                            "cash_account_type": "CACC",
                            "name": "Main",
                        },
                        {
                            "uid": "acc-usd",
                            "identification_hash": "hash-usd",
                            "account_id": {"iban": IBAN},
                            "currency": self.usd_code,
                            "cash_account_type": "CACC",
                            "name": "Main",
                        },
                    ],
                },
            )
        if path.startswith("/sessions/") and request.method == "DELETE":
            self.sessions_deleted.append(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"message": "OK"})
        if path.startswith("/accounts/"):
            uid, what = path.split("/")[2], path.split("/")[3]
            self.psu_seen.append(
                {k: v for k, v in request.headers.items() if k.lower().startswith("psu-")}
            )
            if what == "balances":
                return httpx.Response(
                    200,
                    json={
                        "balances": [
                            {
                                "balance_type": "CLBD",
                                "balance_amount": {"amount": self.balances[uid]},
                            }
                        ]
                    },
                )
            txs = self.eur if uid == "acc-eur" else self.usd
            # Two pages, to follow the continuation key.
            if "continuation_key" not in request.url.params:
                return httpx.Response(
                    200, json={"transactions": txs[:1], "continuation_key": "page2"}
                )
            return httpx.Response(200, json={"transactions": txs[1:], "continuation_key": None})
        return httpx.Response(404, json={"error": "NOT_FOUND"})


@pytest.fixture
def fake(monkeypatch):
    world = FakeEnableBanking()
    transport = httpx.MockTransport(world.handle)
    monkeypatch.setattr(
        ebsync,
        "client_factory",
        lambda app_id, key: ebclient.Client(app_id, key, transport=transport),
    )
    ebsync._aspsp_cache.clear()
    return world


def _set_app(client):
    r = client.put("/api/open-banking/app", json={"app_id": APP_ID.upper(), "private_key": PEM})
    assert r.status_code == 200, r.text
    return r.json()


def _connect(client, fake):
    r = client.post(
        "/api/open-banking/connections",
        json={"aspsp_name": "Revolut", "aspsp_country": "lt", "name": "Revolut"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["url"].startswith("https://bank.example/")
    cid = r.json()["connection"]["id"]
    assert fake.redirect == ebsync.redirect_url()
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert f"open_banking={cid}" in r.headers["location"]
    assert "open_banking_connected=1" in r.headers["location"]
    return cid


def test_application_key_is_checked_stored_encrypted_and_never_returned(client, fake, db):
    r = client.put("/api/open-banking/app", json={"app_id": "nope", "private_key": PEM})
    assert r.status_code == 422
    r = client.put("/api/open-banking/app", json={"app_id": APP_ID, "private_key": "x"})
    assert r.status_code == 422
    st = _set_app(client)
    assert st["set"] and st["app_id"] == APP_ID
    assert st["redirect_registered"] is True and st["active"] is True
    assert "private_key" not in json.dumps(st)
    row = db.get(AppSetting, ebsync.APP_KEY)
    assert row is not None and row.secret is not None
    assert b"PRIVATE KEY" not in row.secret and APP_ID.encode() not in row.secret
    # The ID alone can be corrected without uploading the key again.
    r = client.put("/api/open-banking/app", json={"app_id": APP_ID})
    assert r.status_code == 200 and r.json()["set"]
    banks = client.get("/api/open-banking/banks", params={"country": "LT"}).json()
    assert [b["name"] for b in banks] == ["Another Bank", "Revolut"]


def test_without_an_application_nothing_is_offered(client, fake):
    st = client.get("/api/open-banking/app").json()
    assert st["set"] is False and st["redirect_url"].endswith("/api/open-banking/callback")
    r = client.post(
        "/api/open-banking/connections", json={"aspsp_name": "Revolut", "aspsp_country": "LT"}
    )
    assert r.status_code == 503


def test_connect_and_sync(client, fake, db):
    _set_app(client)
    cid = _connect(client, fake)
    conn = client.get("/api/open-banking/connections").json()[0]
    assert conn["status"] == "new" and conn["has_session"]
    assert [a["currency"] for a in conn["accounts"]] == ["EUR", "USD"]
    # The state is single-use.
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    assert "open_banking_error" in r.headers["location"]

    r = client.post(
        f"/api/open-banking/connections/{cid}/sync", headers={"User-Agent": "Browser/1.0"}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["stats"]["created"] == 4
    eur, usd = out["accounts"]
    assert eur["created"] and eur["currency"] == "EUR" and eur["in_sync"]
    assert usd["created"] and usd["currency"] == "USD" and usd["in_sync"]
    assert eur["bank_balance"] == "157.50" and Decimal(usd["balance"]) == Decimal("80")
    # The user was present: every account call carried the headers the bank wants.
    assert all(set(h) == {"psu-ip-address", "psu-user-agent"} for h in fake.psu_seen)

    accounts = {
        a.currency: a for a in db.scalars(select(Account).where(Account.name.like("Revolut%")))
    }
    # The two currency accounts share an IBAN; only one carries it.
    assert accounts["EUR"].iban == IBAN and accounts["USD"].iban is None
    assert accounts["USD"].name == "Revolut USD ··1000"
    shop = db.scalar(select(Transaction).where(Transaction.pending.is_(True)))
    assert shop is not None and shop.amount == Decimal("30.00")

    # Next sync: the shop booking is booked now, nothing else is new.
    fake.eur[2] = {**fake.eur[2], "status": "BOOK", "booking_date": "2026-12-02"}
    fake.psu_seen.clear()
    db.expire_all()
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert out["stats"]["created"] == 0
    assert out["stats"]["pending_replaced"] == 1
    db.expire_all()
    assert db.scalar(select(Transaction).where(Transaction.pending.is_(True))) is None


@pytest.mark.parametrize("code", ["XXX", None])
def test_an_account_without_a_currency_gets_that_of_its_bookings(client, fake, db, code):
    fake.usd_code = code
    _set_app(client)
    cid = _connect(client, fake)
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert [a["currency"] for a in out["accounts"]] == ["EUR", "USD"]
    assert all(a["in_sync"] for a in out["accounts"])
    # One it has no bookings for: the main currency.
    fake.usd.clear()
    for a in db.scalars(select(Account).where(Account.currency == "USD")).all():
        client.post(f"/api/accounts/{a.id}/reset")
        assert client.delete(f"/api/accounts/{a.id}").status_code == 204
    client.patch("/api/auth/me", json={"currency": "CHF"})
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert [a["currency"] for a in out["accounts"]] == ["EUR", "CHF"]


def test_the_balance_follows_the_banks_own_exchange_rate(client, fake, db):
    fake.eur[0]["transaction_amount"] = {"amount": "20.00", "currency": "USD"}
    _set_app(client)
    cid = _connect(client, fake)

    def eur():
        out = client.post(f"/api/open-banking/connections/{cid}/sync").json()["accounts"][0]
        return out["in_sync"], Decimal(out["balance"])

    assert eur() == (True, Decimal("157.50"))  # no rate yet
    db.add(ExchangeRate(day=date(2026, 1, 1), rates={"USD": "1.25"}))
    db.commit()
    assert eur() == (True, Decimal("157.50"))
    # A difference in an account with only its own currency is still reported.
    fake.balances["acc-usd"] = "81.00"
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()["accounts"]
    assert [a["in_sync"] for a in out] == [True, False]


def test_a_pending_payment_the_bank_dropped_is_cleared(client, fake, db, monkeypatch):
    monkeypatch.setattr(ebsync.unlisted, "GRACE", timedelta(0))
    monkeypatch.setattr(ebsync.unlisted, "LOOKBACK", timedelta(days=36500))
    _set_app(client)
    cid = _connect(client, fake)

    def sync():
        r = client.post(f"/api/open-banking/connections/{cid}/sync")
        db.expire_all()
        return r.json()["stats"]["pending_removed"] if r.status_code == 200 else None

    assert sync() == 0
    dropped = fake.eur.pop()
    # A sync that fails, or that couldn't read every page, says nothing.
    fake.fail["/accounts/"] = (500, "ERROR")
    assert sync() is None
    fake.fail.clear()
    original = ebclient.Client.transactions

    def cut_short(self, *args, **kwargs):
        yield from original(self, *args, **kwargs)
        self.complete = False

    with monkeypatch.context() as m:
        m.setattr(ebclient.Client, "transactions", cut_short)
        assert [sync(), sync()] == [0, 0]
    assert db.scalar(select(Transaction).where(Transaction.pending.is_(True))) is not None
    assert [sync(), sync()] == [0, 1]
    assert db.scalar(select(Transaction).where(Transaction.pending.is_(True))) is None
    fake.eur.append(dropped)
    sync()
    assert db.scalar(select(Transaction).where(Transaction.pending.is_(True))) is not None


def test_background_sync_rate_limit_and_expiry(client, fake, db):
    _set_app(client)
    cid = _connect(client, fake)
    assert client.post(f"/api/open-banking/connections/{cid}/sync").status_code == 200

    # The worker sends no PSU headers, and a bank limit isn't an error to report.
    fake.psu_seen.clear()
    fake.fail["/accounts/"] = (429, "ASPSP_RATE_LIMIT_EXCEEDED")
    assert ebsync.sync_connection(db, cid, interactive=False) is None
    db.commit()
    conn = db.get(OpenBankingConnection, cid)
    assert conn is not None and conn.status == "ok" and "limit" in (conn.status_message or "")
    assert not db.scalars(select(Event).where(Event.type == "bank.sync_failed")).all()

    # An ended consent: approval needed, one notification, no more background tries.
    fake.fail["/accounts/"] = (401, "EXPIRED_SESSION")
    assert ebsync.sync_connection(db, cid, interactive=False) is None
    db.commit()
    db.refresh(conn)
    assert conn.status == "auth_required"
    events = db.scalars(select(Event).where(Event.type == "bank.tan_required")).all()
    assert len(events) == 1
    assert ebsync.sync_connection(db, cid, interactive=False) is None
    assert fake.psu_seen == []

    # Renewing: a new consent for the same connection keeps the accounts.
    fake.fail.clear()
    r = client.post(f"/api/open-banking/connections/{cid}/authorize")
    assert r.status_code == 200
    client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert not any(a["created"] for a in out["accounts"])


def test_denied_consent_and_unknown_state(client, fake):
    _set_app(client)
    r = client.post(
        "/api/open-banking/connections", json={"aspsp_name": "Revolut", "aspsp_country": "LT"}
    )
    cid = r.json()["connection"]["id"]
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "error": "access_denied"},
        follow_redirects=False,
    )
    assert "open_banking_error" in r.headers["location"]
    conn = client.get("/api/open-banking/connections").json()[0]
    assert conn["id"] == cid and conn["status"] == "error" and not conn["has_session"]
    r = client.get(
        "/api/open-banking/callback",
        params={"state": "made-up", "code": "good-code"},
        follow_redirects=False,
    )
    assert "no+longer+valid" in r.headers["location"]
    assert parse_qs(urlsplit(r.headers["location"]).query)["open_banking_error"]


def test_ignoring_an_account_and_removing_the_connection(client, fake, db):
    _set_app(client)
    cid = _connect(client, fake)
    r = client.patch(
        f"/api/open-banking/connections/{cid}", json={"account_map": {"hash-usd": None}}
    )
    assert r.status_code == 200
    assert [a["ignored"] for a in r.json()["accounts"]] == [False, True]
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert [a["currency"] for a in out["accounts"]] == ["EUR"]
    r = client.patch(
        f"/api/open-banking/connections/{cid}", json={"account_map": {"not-ours": None}}
    )
    assert r.status_code == 422

    assert client.delete(f"/api/open-banking/connections/{cid}").status_code == 204
    assert fake.sessions_deleted == ["sess-1"]
    assert client.get("/api/open-banking/connections").json() == []
    # Accounts and bookings stay.
    assert db.scalar(select(Account).where(Account.iban == IBAN)) is not None


def test_session_is_encrypted_and_not_exported(client, fake, db):
    _set_app(client)
    cid = _connect(client, fake)
    conn = db.get(OpenBankingConnection, cid)
    assert conn is not None and conn.session_state and b"sess-1" not in conn.session_state
    data = client.get("/api/export/tallied.json").json()
    rows = data["open_banking_connections"]
    assert rows and "session_state" not in rows[0] and "auth_state" not in rows[0]


def test_reminder_before_the_consent_ends(client, fake, db):
    from tallied.automation.checks import run_daily_checks

    _set_app(client)
    cid = _connect(client, fake)
    client.post(f"/api/open-banking/connections/{cid}/sync")
    conn = db.get(OpenBankingConnection, cid)
    assert conn is not None
    conn.valid_until = datetime.now(UTC) + timedelta(days=5)
    db.commit()
    run_daily_checks(db, conn.user_id)
    run_daily_checks(db, conn.user_id)
    db.commit()
    due = db.scalars(select(Event).where(Event.type == "bank.sca_due")).all()
    assert len(due) == 1 and "Revolut" in due[0].title


def test_accounts_not_linked_at_enable_banking_are_reported(client, fake, db):
    """A restricted application gets an empty account list, not an error."""
    _set_app(client)
    fake.linked = False
    r = client.post(
        "/api/open-banking/connections", json={"aspsp_name": "Revolut", "aspsp_country": "LT"}
    )
    cid = r.json()["connection"]["id"]
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert "open_banking_connected" not in query
    assert "link them" in query["open_banking_error"][0]
    assert fake.sessions_deleted == ["sess-0"]
    conn = client.get("/api/open-banking/connections").json()[0]
    assert conn["status"] == "error" and not conn["has_session"]
    # The worker leaves it alone and keeps the explanation.
    assert ebsync.sync_connection(db, cid) is None
    conn = client.get("/api/open-banking/connections").json()[0]
    assert conn["status"] == "error" and "link them" in conn["status_message"]
    # Linked now: approving again works.
    fake.linked = True
    client.post(f"/api/open-banking/connections/{cid}/authorize")
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    assert "open_banking_connected=1" in r.headers["location"]
    out = client.post(f"/api/open-banking/connections/{cid}/sync", json={}).json()
    assert len(out["accounts"]) == 2


def test_accounts_enable_banking_cannot_read_are_reported(client, fake, db):
    _set_app(client)
    fake.readable = False
    r = client.post(
        "/api/open-banking/connections", json={"aspsp_name": "Revolut", "aspsp_country": "LT"}
    )
    cid = r.json()["connection"]["id"]
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    assert "can%27t+read" in r.headers["location"]
    r = client.post(f"/api/open-banking/connections/{cid}/sync")
    assert r.status_code == 502 and "can't read" in r.json()["detail"]
    assert ebsync.sync_connection(db, cid) is None
    conn = client.get("/api/open-banking/connections").json()[0]
    assert conn["status"] == "error" and conn["last_success_at"] is None


def test_an_older_connection_without_accounts_stops_looking_fine(client, fake, db):
    """Before the check, such a connection synced "ok" with nothing in it."""
    _set_app(client)
    cid = _connect(client, fake)
    conn = db.get(OpenBankingConnection, cid)
    conn.session_accounts = []
    conn.status, conn.last_success_at = "ok", datetime.now(UTC)
    db.commit()
    assert ebsync.sync_connection(db, cid) is None
    assert conn.status == "error" and "link them" in (conn.status_message or "")
    assert ebsync.sync_connection(db, cid) is None
    assert conn.status == "error"  # not "approval has ended"
    events = db.scalars(select(Event).where(Event.type == "bank.sync_failed")).all()
    assert len(events) == 1


def test_approval_started_in_the_app_returns_to_the_app(client, fake):
    _set_app(client)
    r = client.post(
        "/api/open-banking/connections",
        json={"aspsp_name": "Revolut", "aspsp_country": "LT", "app": True},
    )
    cid = r.json()["connection"]["id"]
    assert fake.state and fake.state.endswith(".app")
    r = client.get(
        "/api/open-banking/callback",
        params={"state": fake.state, "code": "good-code"},
        follow_redirects=False,
    )
    assert r.headers["location"] == (
        f"tallied://settings/banks?open_banking={cid}&open_banking_connected=1"
    )
    # A renewal from the web goes back to the web; the marker can't be added afterwards.
    client.post(f"/api/open-banking/connections/{cid}/authorize")
    web_state = fake.state
    assert not web_state.endswith(".app")
    r = client.get(
        "/api/open-banking/callback",
        params={"state": web_state + ".app", "code": "good-code"},
        follow_redirects=False,
    )
    assert r.headers["location"].startswith("tallied://")  # unknown state: error only
    assert "no+longer+valid" in r.headers["location"]
    r = client.get(
        "/api/open-banking/callback",
        params={"state": web_state, "code": "good-code"},
        follow_redirects=False,
    )
    assert r.headers["location"].startswith("http://localhost:8000/settings/banks?")


def test_account_known_from_finanzguru_is_continued(client, fake, db):
    """Finanzguru gave its own ID instead of an IBAN, so nothing but the bookings tells that
    the bank's account is the one already there."""
    head = "Booking date;Account number;Account name;Amount;Balance;Currency;Counterparty;"
    head += "Purpose;Analysis main category;Analysis sub category;Booking ID;Tags;Note"
    names = ["Example Shop", "Corner Cafe", "Sample Books"]
    lines, balance = [], Decimal("300.00")
    # Two older bookings the bank no longer offers, then six both have.
    for i in range(8):
        amount = Decimal(-10 - i)
        balance += amount
        day = date(2026, 9, 1) + timedelta(days=4 * i)
        lines.append(
            f"{day};guru-id;Pocket;{amount};{balance};EUR;{names[i % 3]};bought;Shopping;Fun;"
            f"b{i};holiday;note {i}"
        )
    data = "\n".join([head, *reversed(lines)]).encode()
    r = client.post(
        "/api/imports",
        files={"file": ("export.csv", data)},
        data={"format": "finanzguru", "accounts": '{"guru-id": "new"}'},
    )
    assert r.status_code == 200 and r.json()["created"] == 8, r.text
    pocket = r.json()["batches"][0]["account_id"]

    fake.eur = [
        _tx(
            entry_reference=f"r{i}",
            booking_date=str(date(2026, 9, 1) + timedelta(days=4 * i)),
            transaction_amount={"amount": f"{10 + i}.00", "currency": "EUR"},
            creditor={"name": names[i % 3].upper()},
            creditor_account=None,
            remittance_information=[f"card {i}"],
        )
        for i in range(2, 8)
    ]
    fake.balances["acc-eur"] = str(balance)
    _set_app(client)
    cid = _connect(client, fake)
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    eur = out["accounts"][0]
    assert eur["account_id"] == pocket and eur["imported"] == 0 and eur["in_sync"]
    txs = client.get("/api/transactions", params={"account_id": pocket}).json()
    assert txs["total"] == 8
    assert all(t["category"]["name"] == "Fun" and t["tags"] and t["notes"] for t in txs["items"])
    acct = client.get(f"/api/accounts/{pocket}").json()
    assert acct["name"] == "Pocket" and acct["iban"] == IBAN
    assert Decimal(acct["opening_balance"]) == Decimal("300")
    # The next sync finds nothing new and stays with that account.
    out = client.post(f"/api/open-banking/connections/{cid}/sync").json()
    assert out["stats"]["created"] == 0 and out["accounts"][0]["account_id"] == pocket
