"""An imported file can be downloaded again, exactly as it was uploaded."""

from __future__ import annotations

import io
import json

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from tallied.db.models import ImportFile
from tests.test_original import DATA, _import

CSV = (DATA / "export.csv").read_bytes()


def _batches(client):
    return client.get("/api/imports").json()


def _file(client, batch_id):
    return client.get(f"/api/imports/{batch_id}/file")


@pytest.mark.parametrize("name", ["export.csv", "camt052.xml", "statement.sta"])
def test_download_is_what_was_uploaded(client, checking, name):
    _import(client, name, checking["id"])
    [batch] = _batches(client)
    raw = (DATA / name).read_bytes()
    assert batch["file"]["size"] == len(raw)
    r = _file(client, batch["id"])
    assert r.status_code == 200 and r.content == raw
    assert r.headers["content-disposition"] == f"attachment; filename*=UTF-8''{name}"
    # Never shown as a page of Tallied, whatever is in it.
    assert r.headers["content-type"] == "application/octet-stream"


def test_excel_stays_excel(client, checking):
    wb = Workbook()
    for row in (["Datum", "Betrag", "Empfänger"], ["01.12.2026", "-5,00", "Shop"]):
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(
        "/api/imports",
        files={"file": ("Umsätze neu.xlsx", buf.getvalue())},
        data={"account_id": str(checking["id"])},
    )
    assert r.status_code == 200, r.text
    r = _file(client, r.json()["batch_id"])
    assert r.content == buf.getvalue()
    assert r.headers["content-disposition"].endswith("''Ums%C3%A4tze%20neu.xlsx")


def test_same_file_is_stored_once_and_survives_undo(client, checking, db):
    _import(client, "export.csv", checking["id"])
    _import(client, "export.csv", checking["id"])
    a, b = _batches(client)
    assert a["file"] == b["file"]
    assert db.scalar(select(func.count()).select_from(ImportFile)) == 1
    for batch in (a, b):
        assert client.delete(f"/api/imports/{batch['id']}").status_code == 200
        assert _file(client, batch["id"]).content == CSV


def test_finanzguru_accounts_share_the_file(client, db):
    from tests.test_finanzguru import HEADER, row

    def line(iban, name, bid):
        cells = (iban, name, "-10,00", "Shop", "", "Order", "Shopping", "", "no", "Card")
        return row("2026-12-01", *cells, bid)

    text = "\n".join([HEADER, line("DE00", "Giro", "b0"), line("DE01", "Second", "b1")])
    files = {"file": ("fg.csv", text.encode())}
    found = client.post("/api/imports/detect", files=files).json()["accounts"]
    r = client.post(
        "/api/imports",
        files=files,
        data={"format": "finanzguru", "accounts": json.dumps({a["key"]: "new" for a in found})},
    )
    assert r.status_code == 200, r.text
    ids = [b["batch_id"] for b in r.json()["batches"]]
    assert len(ids) == 2
    assert all(_file(client, i).content == text.encode() for i in ids)
    assert db.scalar(select(func.count()).select_from(ImportFile)) == 1


def test_splitwise_keeps_the_file_but_not_for_a_dry_run(client, checking, db):
    from tests.test_shared import FILE, run

    run(client, dry_run="true")
    assert db.scalar(select(func.count()).select_from(ImportFile)) == 0
    batch = run(client)["batch_id"]
    assert _file(client, batch).content == FILE.encode()


def test_from_a_transaction(client, checking):
    _import(client, "camt052.xml", checking["id"])
    [tx] = client.get("/api/transactions", params={"q": "is:pending"}).json()["items"]
    [raw] = client.get(f"/api/transactions/{tx['id']}/raw").json()
    [batch] = _batches(client)
    assert raw["file"] == {"batch_id": batch["id"], "size": batch["file"]["size"]}


def test_imports_from_before_have_no_file(client, checking, db):
    _import(client, "export.csv", checking["id"])
    db.delete(db.scalar(select(ImportFile)))
    db.commit()
    [batch] = _batches(client)
    assert batch["file"] is None
    assert _file(client, batch["id"]).status_code == 404


def test_only_your_own(client, checking, db):
    from tallied.db.models import ImportBatch, User

    other = User(username="other@example.org", name="O", password_hash="x")
    db.add(other)
    db.flush()
    f = ImportFile(user_id=other.id, sha256="0" * 64, size=1, data=b"x")
    db.add(f)
    db.flush()
    batch = ImportBatch(user_id=other.id, importer="csv", filename="x.csv", file_id=f.id)
    db.add(batch)
    db.commit()
    assert _file(client, batch.id).status_code == 404


def test_reset_deletes_the_files(client, checking, db):
    _import(client, "export.csv", checking["id"])
    me = client.get("/api/auth/me").json()
    r = client.post("/api/auth/me/reset", json={"confirm": me["username"]})
    assert r.status_code == 200, r.text
    assert db.scalar(select(func.count()).select_from(ImportFile)) == 0
