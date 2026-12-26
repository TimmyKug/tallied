"""CSV import with auto-detection and saved column mappings.

German bank exports usually have a preamble (account info, balance lines) before the
header, `;` as delimiter, `1.234,56` amounts, `dd.mm.yyyy` dates and cp1252 encoding.
`sniff()` figures all of that out and guesses which column is which; the UI shows the
guess and lets the user correct it, then saves the mapping as a profile.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from tallied.importers.base import Entry, ImportErrorMessage, open_zip

FIELDS = (
    "date",
    "value_date",
    "amount",
    "debit",
    "credit",
    "currency",
    "counterparty",
    "payee",
    "payer",
    "iban",
    "bic",
    "description",
    "booking_text",
    "end_to_end_id",
    "mandate_id",
    "creditor_id",
    "reference",
    "category",
    "direction",
    "own_iban",
)

# Header keywords (lowercase, without punctuation) → field. First match wins.
HEADER_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("value_date", ("valuta", "wertstellung", "value date", "valutadatum")),
    (
        "date",
        (
            "buchungstag",
            "buchungsdatum",
            "buchung",
            "datum",
            "date",
            "booking date",
            "transaction date",
            "started date",
            "completed date",
        ),
    ),
    ("debit", ("soll", "debit", "ausgang", "lastschrift betrag", "money out", "paid out")),
    ("credit", ("haben", "credit", "eingang", "money in", "paid in")),
    ("amount", ("betrag", "umsatz", "amount", "betrag eur", "betrag (€)", "value")),
    ("currency", ("währung", "waehrung", "currency", "whrg")),
    (
        "iban",
        (
            "iban",
            "kontonummer/iban",
            "konto",
            "account number",
            "iban zahlungsbeteiligter",
            "iban auftraggeber",
            "partner iban",
            "gegenkonto",
        ),
    ),
    ("bic", ("bic", "bic (swift-code)", "swift")),
    # Some banks (DKB) have one column for whom you paid and one for who paid you.
    ("payee", ("zahlungsempfänger*in", "zahlungsempfaenger*in")),
    ("payer", ("zahlungspflichtige*r",)),
    (
        "counterparty",
        (
            "beguenstigter/zahlungspflichtiger",
            "begünstigter/zahlungspflichtiger",
            "zahlungsempfänger",
            "empfänger",
            "auftraggeber",
            "name zahlungsbeteiligter",
            "auftraggeber/empfänger",
            "partner name",
            "auftraggeber / begünstigter",
            "payee",
            "name",
            "counterparty",
            "merchant",
            "beschreibung",
        ),
    ),
    (
        "description",
        (
            "verwendungszweck",
            "buchungsdetails",
            "purpose",
            "reference",
            "description",
            "memo",
            "notes",
            "zweck",
        ),
    ),
    ("booking_text", ("buchungstext", "umsatzart", "transaktionstyp", "type", "vorgang")),
    ("end_to_end_id", ("end-to-end-referenz", "end-to-end-id", "eref", "kundenreferenz")),
    ("mandate_id", ("mandatsreferenz", "mandate reference", "mref")),
    ("creditor_id", ("gläubiger-id", "glaeubiger id", "gläubiger id", "creditor id", "cred")),
    ("category", ("kategorie", "category", "hauptkategorie")),
    # The account the file belongs to (exact names only: see _OWN_ACCOUNT).
    ("own_iban", ("iban auftragskonto", "auftragskonto")),
]

DATE_FORMATS = (
    "%d.%m.%Y",
    "%d.%m.%y",
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%Y-%m-%d %H:%M:%S",
    "%d.%m.%Y %H:%M",
)


@dataclass
class CsvConfig:
    delimiter: str = ";"
    encoding: str = "utf-8"
    skip_rows: int = 0
    decimal: str = ","
    date_format: str = "%d.%m.%Y"
    # field name → column index (description may combine several columns).
    columns: dict[str, int] = field(default_factory=dict)
    description_columns: list[int] = field(default_factory=list)
    invert_amount: bool = False
    # For files with a separate direction column ("S"/"H", "Debit"/"Credit").
    debit_markers: list[str] = field(default_factory=lambda: ["s", "soll", "debit", "d", "-"])

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CsvConfig:
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        cfg = cls(**known)
        cfg.columns = {k: int(v) for k, v in cfg.columns.items() if v is not None and v != ""}
        return cfg

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Bank exports recognised by columns only that bank has together.
_KNOWN_HEADERS: list[tuple[str, frozenset[str]]] = [
    ("DKB", frozenset({"buchungsdatum", "zahlungspflichtige*r", "zahlungsempfänger*in"})),
    (
        "Volksbank Raiffeisenbank",
        frozenset({"bezeichnung auftragskonto", "name zahlungsbeteiligter"}),
    ),
    (
        "Sparkasse",
        frozenset({"auftragskonto", "beguenstigter/zahlungspflichtiger", "kontonummer/iban"}),
    ),
    ("comdirect", frozenset({"wertstellung (valuta)", "vorgang", "umsatz in eur"})),
    ("ING", frozenset({"buchung", "auftraggeber/empfänger", "buchungstext", "saldo"})),
    ("N26", frozenset({"partner name", "partner iban", "payment reference"})),
]


def known_source(header: list[str]) -> str | None:
    """The bank a CSV header belongs to, or None."""
    names = {_norm_header(h) for h in header}
    return next((label for label, needed in _KNOWN_HEADERS if needed <= names), None)


def decode(data: bytes, encoding: str | None = None) -> tuple[str, str]:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8"), "utf-8"
    for enc in ([encoding] if encoding else []) + ["utf-8", "cp1252", "latin-1"]:
        try:
            return data.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    raise ImportErrorMessage("could not decode the file")


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", h.strip().strip('"').lower())


# Columns about the account the file belongs to, not the other party.
_OWN_ACCOUNT = ("auftragskonto", "kontoname", "account name", "saldo", "kontostand", "balance")


def _guess_columns(header: list[str]) -> tuple[dict[str, int], list[int]]:
    cols: dict[str, int] = {}
    names = [_norm_header(h) for h in header]

    def free(i: int) -> bool:
        return i not in cols.values()

    # Exact names first (so "IBAN Zahlungsbeteiligter" beats a loose "konto" match), then
    # "contains" matches for longer hints, never on columns describing the own account.
    for fld, hints in HEADER_HINTS:
        for i, name in enumerate(names):
            if free(i) and name in hints:
                cols[fld] = i
                break
    for fld, hints in HEADER_HINTS:
        if fld in cols or fld in ("amount", "date"):
            continue
        for i, name in enumerate(names):
            if (
                free(i)
                and not any(o in name for o in _OWN_ACCOUNT)
                and any(h in name for h in hints if len(h) > 4)
            ):
                cols[fld] = i
                break
    # Last resort for date/amount: any column containing a hint.
    for fld in ("date", "amount"):
        if fld not in cols:
            for i, name in enumerate(names):
                if (
                    free(i)
                    and not any(o in name for o in _OWN_ACCOUNT)
                    and any(h in name for h in dict(HEADER_HINTS)[fld])
                ):
                    cols[fld] = i
                    break
    if "description" not in cols:
        # comdirect: "Vorgang" is the booking text, "Buchungstext" holds the details.
        for i, name in enumerate(names):
            if free(i) and name in dict(HEADER_HINTS)["booking_text"]:
                cols["description"] = i
                break
    if "counterparty" in cols and ("payee" in cols or "payer" in cols):
        del cols["counterparty"]
    desc = [cols["description"]] if "description" in cols else []
    return cols, desc


def _parse_decimal(raw: str, decimal_sep: str) -> Decimal:
    s = raw.strip().removeprefix("'")  # "'-1.00": escaped against spreadsheet formulas
    s = s.replace(" ", "").replace(" ", "").replace("€", "").replace("EUR", "")
    s = s.replace("+", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if decimal_sep == ",":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    if s.endswith("-"):
        s, neg = s[:-1], True
    try:
        v = Decimal(s)
    except InvalidOperation as e:
        raise ValueError(f"not an amount: {raw!r}") from e
    return -v if neg else v


def _parse_date(raw: str, fmt: str) -> date:
    raw = raw.strip()
    try:
        return datetime.strptime(raw, fmt).date()
    except ValueError:
        for f in DATE_FORMATS:
            try:
                return datetime.strptime(raw, f).date()
            except ValueError:
                continue
    try:  # timestamps such as 2026-01-05T00:00:00+01:00
        return datetime.fromisoformat(raw).date()
    except ValueError:
        pass
    raise ValueError(f"not a date: {raw!r}")


def _rows(text: str, delimiter: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def sniff(data: bytes) -> dict[str, Any]:
    """Guess the config of a CSV file. Returns config, header and sample rows."""
    text, encoding = decode(data)
    lines = text.splitlines()
    sample = "\n".join(lines[:50])
    counts = {d: sample.count(d) for d in (";", ",", "\t", "|")}
    delimiter = max(counts, key=lambda d: counts[d])
    rows = _rows(text, delimiter)
    if not rows:
        raise ImportErrorMessage("the file is empty")
    # Header row: the first row with the modal column count and mostly non-numeric cells.
    widths = [len(r) for r in rows if len(r) > 2] or [len(r) for r in rows if len(r) > 1]
    if not widths:
        raise ImportErrorMessage("could not find columns in this file")
    # The table is the most common width; on a tie (short files) the wider one, since
    # preamble lines are "label;value" pairs.
    modal = max(set(widths), key=lambda w: (widths.count(w), w))
    skip = 0
    for i, r in enumerate(rows):
        if len(r) == modal and sum(1 for c in r if c.strip() and not re.search(r"\d", c)) >= max(
            2, modal // 2
        ):
            skip = i
            break
    header = rows[skip]
    body = [r for r in rows[skip + 1 :] if len(r) == modal and any(c.strip() for c in r)]
    columns, desc = _guess_columns(header)
    # Decimal separator and date format from the data.
    decimal_sep, date_fmt = ",", "%d.%m.%Y"
    amount_col = columns.get("amount", columns.get("debit", columns.get("credit")))
    if amount_col is not None:
        vals = [r[amount_col].strip().rstrip("-") for r in body[:50] if r[amount_col].strip()]
        # "1.234,56" / "-12,99": comma. "-12.99" / "3100.0" with no comma anywhere: point.
        # "1,234.56": point. "1.234" alone stays ambiguous and keeps the German default.
        no_comma = not any("," in v for v in vals)
        if (no_comma and any(re.search(r"\.\d{1,2}$", v) for v in vals)) or any(
            re.search(r",\d{3}\.\d{1,2}$", v) for v in vals
        ):
            decimal_sep = "."
    if "date" in columns:
        vals = [r[columns["date"]].strip() for r in body[:30] if r[columns["date"]].strip()]
        for fmt in DATE_FORMATS:
            try:
                for v in vals:
                    datetime.strptime(v, fmt)
                date_fmt = fmt
                break
            except ValueError:
                continue
    cfg = CsvConfig(
        delimiter=delimiter,
        encoding=encoding,
        skip_rows=skip,
        decimal=decimal_sep,
        date_format=date_fmt,
        columns=columns,
        description_columns=desc,
    )
    return {"config": cfg.to_dict(), "header": header, "rows": body[:10], "row_count": len(body)}


def named_cells(header: list[str], row: list[str]) -> dict[str, str]:
    """A row as the file has it: column name → cell. Unnamed and repeated names get the
    column's number."""
    out: dict[str, str] = {}
    for i, cell in enumerate(row):
        name = header[i].strip() if i < len(header) else ""
        if not name or name in out:
            name = f"{name} (column {i + 1})".strip()
        out[name] = cell
    return out


def parse_csv(data: bytes, config: dict[str, Any]) -> tuple[list[Entry], list[str]]:
    """Parse with a config. Returns entries and per-row error messages."""
    cfg = CsvConfig.from_dict(config)
    if "date" not in cfg.columns:
        raise ImportErrorMessage("map a date column")
    if not ({"amount"} & cfg.columns.keys() or {"debit", "credit"} & cfg.columns.keys()):
        raise ImportErrorMessage("map an amount column (or debit/credit columns)")
    text, _ = decode(data, cfg.encoding)
    header, *rows = _rows(text, cfg.delimiter)[cfg.skip_rows :] or [[]]
    entries: list[Entry] = []
    errors: list[str] = []

    def col(r: list[str], name: str) -> str | None:
        i = cfg.columns.get(name)
        if i is None or i >= len(r):
            return None
        v = r[i].strip()
        return v or None

    for n, r in enumerate(rows, start=cfg.skip_rows + 2):
        if not any(c.strip() for c in r):
            continue
        try:
            booking = _parse_date(col(r, "date") or "", cfg.date_format)
            if "amount" in cfg.columns:
                amount = _parse_decimal(col(r, "amount") or "0", cfg.decimal)
            else:
                debit = col(r, "debit")
                credit = col(r, "credit")
                amount = (_parse_decimal(credit, cfg.decimal) if credit else Decimal(0)) - (
                    abs(_parse_decimal(debit, cfg.decimal)) if debit else Decimal(0)
                )
            direction = (col(r, "direction") or "").lower()
            if direction and direction in cfg.debit_markers and amount > 0:
                amount = -amount
            if cfg.invert_amount:
                amount = -amount
            desc_cols = cfg.description_columns or (
                [cfg.columns["description"]] if "description" in cfg.columns else []
            )
            description = " ".join(
                " ".join(r[i].split()) for i in desc_cols if i < len(r) and r[i].strip()
            )
            value_date = col(r, "value_date")
            counterparty = col(r, "counterparty")
            if counterparty is None:
                counterparty = col(r, "payee" if amount < 0 else "payer")
            if counterparty is None:
                counterparty = _counterparty_from_text(description)
            entries.append(
                Entry(
                    booking_date=booking,
                    value_date=_parse_date(value_date, cfg.date_format) if value_date else None,
                    amount=amount,
                    currency=(col(r, "currency") or "").upper(),  # none: the account's
                    counterparty_name=counterparty,
                    counterparty_iban=col(r, "iban"),
                    counterparty_bic=col(r, "bic"),
                    purpose=description,
                    booking_text=col(r, "booking_text"),
                    end_to_end_id=col(r, "end_to_end_id"),
                    mandate_id=col(r, "mandate_id"),
                    creditor_id=col(r, "creditor_id"),
                    bank_reference=col(r, "reference"),
                    category_hint=col(r, "category"),
                    original=named_cells(header, r),
                )
            )
        except ValueError as e:
            errors.append(f"row {n}: {e}")
    return entries, errors


_PARTY_IN_TEXT = re.compile(
    r"\b(?:Auftraggeber|Empfänger|Empfaenger|Zahlungspflichtiger|Begünstigter):\s*(.+?)"
    r"(?=\s+(?:Buchungstext|Kto/IBAN|IBAN|BLZ/BIC|Ref\.|Verwendungszweck):|$)"
)


def _counterparty_from_text(text: str) -> str | None:
    """Banks that put everything into one column (comdirect): "Auftraggeber: X Buchungstext: …"."""
    m = _PARTY_IN_TEXT.search(text)
    return m.group(1).strip() or None if m else None


_IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$")


def statement_iban(data: bytes, config: dict[str, Any]) -> str | None:
    """The file's own account IBAN, from the column mapped as own_iban (first valid value)."""
    cfg = CsvConfig.from_dict(config)
    i = cfg.columns.get("own_iban")
    if i is None:
        return None
    text, _ = decode(data, cfg.encoding)
    for r in _rows(text, cfg.delimiter)[cfg.skip_rows + 1 :]:
        v = r[i].replace(" ", "").upper() if i < len(r) else ""
        if _IBAN.match(v):
            return v
    return None


def is_xlsx(data: bytes) -> bool:
    """An Excel workbook (a zip with xl/workbook.xml), as opposed to zipped camt files."""
    if data[:2] != b"PK":
        return False
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "xl/workbook.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def xlsx_to_csv(data: bytes) -> bytes:
    """The first sheet of an Excel export as semicolon CSV, so the CSV wizard handles it.

    Dates become YYYY-MM-DD and numbers use a decimal point, which the sniffer recognises.
    """
    from openpyxl import load_workbook

    open_zip(data).close()  # size check before openpyxl unpacks anything
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        raise ImportErrorMessage(f"could not read this Excel file: {e}") from e
    ws = wb.worksheets[0]
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\n")
    for row in ws.iter_rows(values_only=True):
        cells: list[str] = []
        for v in row:
            if v is None:
                cells.append("")
            elif isinstance(v, datetime):
                cells.append(
                    v.date().isoformat()
                    if v.time() == datetime.min.time()
                    else v.replace(microsecond=0).isoformat(" ")
                )
            elif isinstance(v, date):
                cells.append(v.isoformat())
            elif isinstance(v, float):
                cells.append(format(Decimal(repr(v)), "f"))
            else:
                cells.append(str(v))
        if any(c.strip() for c in cells):
            w.writerow(cells)
    wb.close()
    return out.getvalue().encode("utf-8")
