from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tallied.importers.camt import parse_camt
from tallied.importers.csv_import import parse_csv, sniff, statement_iban
from tallied.importers.mt940_import import parse_mt940

DATA = Path(__file__).parent / "data"


def test_parse_camt():
    [st] = parse_camt((DATA / "camt052.xml").read_bytes())
    assert st.account_iban == "DE89370400440532013000"
    assert len(st.entries) == 4
    salary, stream, groc, fuel = st.entries
    assert salary.amount == Decimal("2500.00")
    assert salary.counterparty_name == "Example Employer GmbH"
    assert stream.amount == Decimal("-12.99")
    assert stream.mandate_id == "MANDATE-STREAM-1"
    assert stream.creditor_id == "NL00ZZZ999999990000"
    assert fuel.pending is True and not groc.pending


def test_parse_mt940():
    st = parse_mt940((DATA / "statement.sta").read_bytes())
    assert len(st.entries) == 2
    gym, refund = st.entries
    assert gym.amount == Decimal("-45.00")
    assert gym.counterparty_name == "Pulse Gym"
    assert gym.mandate_id == "GYM-0042"
    assert refund.amount == Decimal("120.00")


def test_sniff_and_parse_csv():
    data = (DATA / "export.csv").read_bytes()
    s = sniff(data)
    cfg = s["config"]
    assert cfg["delimiter"] == ";"
    assert cfg["skip_rows"] == 3
    assert cfg["decimal"] == ","
    assert {"date", "amount"} <= set(cfg["columns"])
    entries, errors = parse_csv(data, cfg)
    assert not errors
    assert [e.amount for e in entries] == [
        Decimal("2500.00"),
        Decimal("-12.99"),
        Decimal("-63.20"),
        Decimal("-200.00"),
    ]
    assert entries[1].counterparty_name == "Streamflix Europe B.V."


def _upload(client, name, account_id=None, path="/api/imports", **form):
    data = (DATA / name).read_bytes()
    if account_id is not None:
        form["account_id"] = str(account_id)
    return client.post(path, files={"file": (name, data)}, data=form)


def test_detect(client, checking):
    r = _upload(client, "camt052.xml", path="/api/imports/detect")
    body = r.json()
    assert body["format"] == "camt"
    assert body["account_id"] == checking["id"]
    assert body["count"] == 4
    r = _upload(client, "export.csv", path="/api/imports/detect")
    assert r.json()["format"] == "csv" and r.json()["count"] == 4
    assert _upload(client, "statement.sta", path="/api/imports/detect").json()["format"] == "mt940"


def test_import_dedupes_and_undoes(client, checking):
    r = _upload(client, "camt052.xml", checking["id"])
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 4
    again = _upload(client, "camt052.xml", checking["id"]).json()
    assert again["created"] == 0 and again["duplicates"] == 4
    page = client.get("/api/transactions", params={"q": "is:pending"}).json()
    assert page["total"] == 1
    batch_id = r.json()["batch_id"]
    assert client.delete(f"/api/imports/{batch_id}").json()["deleted"] == 4
    assert client.get("/api/transactions").json()["total"] == 0


def test_import_rejects_wrong_account(client, checking, savings):
    r = _upload(client, "camt052.xml", savings["id"])
    assert r.status_code == 409


def test_csv_transfer_to_own_account(client, checking, savings):
    r = _upload(client, "export.csv", checking["id"])
    assert r.json()["created"] == 4
    page = client.get("/api/transactions", params={"q": "type:transfer"}).json()
    assert page["total"] == 1
    assert page["items"][0]["destination"]["id"] == savings["id"]


def test_pending_replaced_by_booked(client, checking):
    _upload(client, "camt052.xml", checking["id"])
    booked = (DATA / "camt052.xml").read_text().replace("<Cd>PDNG</Cd>", "<Cd>BOOK</Cd>")
    r = client.post(
        "/api/imports",
        files={"file": ("b.xml", booked.encode())},
        data={"account_id": str(checking["id"])},
    )
    assert r.json()["pending_replaced"] == 1
    assert client.get("/api/transactions", params={"q": "is:pending"}).json()["total"] == 0
    assert client.get("/api/transactions").json()["total"] == 4


@pytest.mark.parametrize(
    ("status", "pending"),
    [
        ("<Sts>PDNG</Sts>", True),
        ("<Sts><Prtry>VORM</Prtry></Sts>", True),
        ("<Sts><Cd>INFO</Cd></Sts>", True),
        ("<Sts><Cd>FUTR</Cd></Sts>", True),
        ("<Sts>BOOK</Sts>", False),
        ("", False),
    ],
)
def test_only_booked_camt_entries_count_as_booked(status, pending):
    from tallied.importers.camt import parse_camt

    camt = (DATA / "camt052.xml").read_text().replace("<Sts><Cd>PDNG</Cd></Sts>", status)
    assert parse_camt(camt.encode())[0].entries[-1].pending is pending


def _workbook() -> bytes:
    """An export as finance apps write it: Excel, real dates and numbers, a category column."""
    import io
    from datetime import date as d

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Buchungstag", "Empfänger", "Verwendungszweck", "Betrag", "Kategorie"])
    ws.append([d(2026, 3, 2), "FreshMarkt", "Einkauf", -42.17, "Groceries"])
    ws.append([d(2026, 3, 1), "Example GmbH", "Gehalt März", 3100.0, "Salary"])
    ws.append([None, None, None, None, None])
    ws.append([d(2026, 3, 5), "Streamflix", "Abo", -12.99, "Streaming"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_import_keeps_categories(client, checking):
    data = _workbook()
    detect = client.post("/api/imports/detect", files={"file": ("export.xlsx", data)}).json()
    assert detect["format"] == "csv" and detect["count"] == 3
    r = client.post(
        "/api/imports",
        files={"file": ("export.xlsx", data)},
        data={"account_id": str(checking["id"])},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3
    groceries = client.get("/api/transactions", params={"q": "category:groceries"}).json()
    assert groceries["total"] == 1
    assert groceries["items"][0]["amount"] == "42.1700"
    assert client.get("/api/transactions", params={"q": "category:streaming"}).json()["total"] == 1


# Header layouts of common German bank exports, with synthetic rows (tests/data/banks).
BANK_EXPORTS = sorted(p.stem for p in (DATA / "banks").glob("*.csv"))


@pytest.mark.parametrize("bank", BANK_EXPORTS)
def test_sniff_common_bank_exports(bank):
    data = (DATA / "banks" / f"{bank}.csv").read_bytes()
    entries, errors = parse_csv(data, sniff(data)["config"])
    assert not errors
    [e] = entries
    assert e.booking_date == date(2026, 11, 3)
    assert e.amount == Decimal("-23.45")
    assert e.counterparty_name == "REWE Markt GmbH"
    assert "REWE SAGT DANKE" in e.purpose or bank == "n26"
    if bank == "atruvia":
        assert statement_iban(data, sniff(data)["config"]) == "DE00123456780000000000"
    # Never the account holder's own account as the other party's IBAN.
    assert e.counterparty_iban in (None, "DE00999", "DE00999999990000000001")


def test_zip_bomb_and_damaged_zip_rejected(monkeypatch):
    import io
    import zipfile

    from tallied.importers import base
    from tallied.importers.base import ImportErrorMessage

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xml", b"<x/>" + b" " * 5000)
    monkeypatch.setattr(base, "MAX_UNZIPPED", 1000)
    with pytest.raises(ImportErrorMessage, match="unpacks to more"):
        parse_camt(buf.getvalue())
    with pytest.raises(ImportErrorMessage, match="damaged"):
        parse_camt(b"PK\x03\x04 not really a zip")


def test_bank_sync_and_csv_export_of_the_same_booking_merge(client, checking, db):
    from tallied.db.models import Account, Transaction
    from tallied.importers.base import Entry
    from tallied.importers.pipeline import import_entries

    acct = db.get(Account, checking["id"])
    assert acct is not None

    def coffee(purpose: str, e2e: str | None = None) -> Entry:
        return Entry(
            booking_date=date(2026, 3, 3),
            amount=Decimal("-3.20"),
            counterparty_name="Corner Cafe",
            counterparty_iban="DE02120300000000202051",
            purpose=purpose,
            end_to_end_id=e2e,
        )

    synced = [
        coffee("KARTENZAHLUNG 03.03 Corner Cafe", "E2E-1"),
        coffee("KARTENZAHLUNG 03.03 Corner Cafe", "E2E-2"),
    ]
    _, s1 = import_entries(db, acct.user_id, acct, synced, source="fints-camt", notify=False)
    assert s1.created == 2
    # The same two coffees from a CSV export (different purpose text, no references),
    # plus a third that the sync didn't have.
    exported = [coffee("Kartenzahlung Corner Cafe") for _ in range(3)]
    _, s2 = import_entries(db, acct.user_id, acct, exported, source="csv", notify=False)
    assert (s2.duplicates, s2.created) == (2, 1)
    # Within one source, identical bookings are never merged by this rule.
    _, s3 = import_entries(
        db,
        acct.user_id,
        acct,
        [coffee("Kartenzahlung Corner Cafe extra")],
        source="csv",
        notify=False,
    )
    assert s3.created == 1
    db.commit()
    n = db.query(Transaction).filter(Transaction.source_id == acct.id).count()
    assert n == 4
