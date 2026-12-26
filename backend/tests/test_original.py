"""What a bank or file sent for a transaction is kept as it came, and can be looked up."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from tallied.db.models import RawRecord
from tallied.importers import csv_import, finanzguru
from tallied.importers.base import Entry
from tallied.importers.camt import parse_camt
from tallied.importers.enablebanking.sync import entries_from_transactions
from tallied.importers.mt940_import import parse_mt940

DATA = Path(__file__).parent / "data"


def _import(client, name, account_id):
    r = client.post(
        "/api/imports",
        files={"file": (name, (DATA / name).read_bytes())},
        data={"account_id": str(account_id)},
    )
    assert r.status_code == 200, r.text


def test_camt_keeps_the_entrys_xml():
    pending = parse_camt((DATA / "camt052.xml").read_bytes())[0].entries[-1]
    xml = pending.original["camt"]
    assert "<Cd>PDNG</Cd>" in xml and "Vormerkung Fuel Station" in xml
    assert "Corner Grocer" not in xml


def test_camt_batch_keeps_only_its_own_payment():
    one = "<TxDtls><Amt Ccy='EUR'>4.00</Amt><RmtInf><Ustrd>first</Ustrd></RmtInf></TxDtls>"
    two = "<TxDtls><Amt Ccy='EUR'>6.00</Amt><RmtInf><Ustrd>second</Ustrd></RmtInf></TxDtls>"
    camt = f"""<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.052.001.08"><Rpt><Ntry>
      <Amt Ccy="EUR">10.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>
      <BookgDt><Dt>2026-03-01</Dt></BookgDt><NtryDtls>{one}{two}</NtryDtls>
      </Ntry></Rpt></Document>"""
    a, b = parse_camt(camt.encode())[0].entries
    assert (a.amount, b.amount) == (Decimal("-4.00"), Decimal("-6.00"))
    assert "first" in a.original["camt"] and "second" not in a.original["camt"]
    assert "second" in b.original["camt"] and "first" not in b.original["camt"]


def test_mt940_keeps_the_entrys_lines():
    first, second = parse_mt940((DATA / "statement.sta").read_bytes()).entries
    assert first.original["mt940"].startswith(":61:2603050305DR45,00NDDTNONREF\n:86:105?00")
    assert second.original["mt940"].startswith(":61:2603100310CR120,00")
    assert ":62F:" not in second.original["mt940"]


def test_api_answers_and_rows_are_kept_whole():
    answer = {
        "transaction_amount": {"amount": "5.00", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "status": "PDNG",
        "value_date": "2026-11-02",
        "something_new": [1, 2],
    }
    [e] = entries_from_transactions([answer])
    assert e.original == answer
    data = (DATA / "export.csv").read_bytes()
    entries, _errors = csv_import.parse_csv(data, csv_import.sniff(data)["config"])
    assert list(entries[0].original)[:2] == ["Buchungstag", "Valuta"]
    assert csv_import.named_cells(["A", "", "A"], ["1", "2", "3", "4"]) == {
        "A": "1",
        "(column 2)": "2",
        "A (column 3)": "3",
        "(column 4)": "4",
    }


def test_finanzguru_keeps_a_split_bookings_rows():
    from tests.test_finanzguru import HEADER, row

    whole = (
        "2026-12-01",
        "DE00",
        "Giro",
        "-10,00",
        "Shop",
        "",
        "Order",
        "Shopping",
        "",
        "no",
        "Card",
    )
    parts = [
        row(*whole[:3], amount, *whole[4:], bid, parent="b1")
        for amount, bid in (("-4,00", "p1"), ("-6,00", "p2"))
    ]
    plain = finanzguru.parse_finanzguru("\n".join([HEADER, row(*whole, "b0")]).encode())
    [e] = plain.accounts[0].entries
    assert set(e.original) == set(HEADER.split(";"))
    split = finanzguru.parse_finanzguru("\n".join([HEADER, row(*whole, "b1"), *parts]).encode())
    [e] = split.accounts[0].entries
    assert len(e.parts) == 2 and len(e.original) == 3


def test_original_does_not_change_the_fingerprint():
    a = Entry(booking_date=__import__("datetime").date(2026, 1, 1), amount=Decimal(1))
    before = a.fingerprint()
    a.original = {"x": "nul\x00", "d": Decimal("1.5")}
    assert a.fingerprint() == before
    assert a.to_json()["original"] == {"x": "nul", "d": "1.5"}


def test_raw_data_of_a_transaction(client, checking, db):
    _import(client, "camt052.xml", checking["id"])
    [tx] = client.get("/api/transactions", params={"q": "is:pending"}).json()["items"]
    [raw] = client.get(f"/api/transactions/{tx['id']}/raw").json()
    assert raw["origin"]["source"] == "camt" and raw["origin"]["name"] == "camt052.xml"
    assert raw["pending"] is True and "PDNG" in raw["original"]["camt"]
    assert raw["fields"]["amount"] == "-20.00" and "original" not in raw["fields"]
    # Lists stay small: the original is only there on request.
    assert "original" not in str(tx)
    assert client.get("/api/transactions/999999/raw").status_code == 404


def test_old_records_get_the_original_when_listed_again(client, checking, db):
    _import(client, "camt052.xml", checking["id"])
    for raw in db.scalars(select(RawRecord)):
        raw.payload = {k: v for k, v in raw.payload.items() if k != "original"}
    db.commit()
    [tx] = client.get("/api/transactions", params={"q": "is:pending"}).json()["items"]
    url = f"/api/transactions/{tx['id']}/raw"
    assert client.get(url).json()[0]["original"] is None
    _import(client, "camt052.xml", checking["id"])
    [raw] = client.get(url).json()
    assert "PDNG" in raw["original"]["camt"]
