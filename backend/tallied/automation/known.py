"""Starter knowledge: well-known merchants mapped to the default categories.

The classifier and payee memory learn from what the user categorised, so a fresh import of
years of history would arrive almost entirely uncategorised. This list fills that gap: it
runs last, only on transactions nothing else categorised, only into categories that still
exist under their default names (renamed or deleted ones are skipped, never recreated), and
marks what it sets as "known" (never locked), so any correction wins and is remembered.
Mostly German and pan-European chains for now; contributions welcome.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.automation.memory import counterparty_of
from tallied.db.models import Category, Transaction, TransactionType

OUT, IN = TransactionType.WITHDRAWAL, TransactionType.DEPOSIT

# (pattern on upper-cased, umlaut-folded "counterparty description", category, direction)
_KNOWN: list[tuple[str, str, TransactionType]] = [
    # groceries
    (
        r"\b(REWE|EDEKA|E CENTER|LIDL|ALDI|KAUFLAND|NETTO|PENNY|NORMA|TEGUT|GLOBUS|"
        r"MARKTKAUF|DENNS|ALNATURA|BIO COMPANY|HIT MARKT|FAMILA|COMBI)\b",
        "Groceries",
        OUT,
    ),
    (r"\b(DM[- ]?(DROGERIE|MARKT|FIL)|ROSSMANN|BUDNI)\b", "Shopping / Household", OUT),
    (r"\bAPOTHEKE\b|\b(SHOP APOTHEKE|DOCMORRIS)\b", "Health / Pharmacy", OUT),
    (r"\bIKEA\b|\b(POCO|ROLLER|XXXLUTZ|SEGMUELLER|HOEFFNER)\b", "Housing / Furniture", OUT),
    (r"\b(OBI|BAUHAUS|HORNBACH|TOOM|HAGEBAU)\b", "Shopping / Household", OUT),
    # eating out
    (r"\b(LIEFERANDO|WOLT|UBER EATS)\b", "Eating out / Takeaway", OUT),
    (
        r"\b(MCDONALDS|MC DONALDS|BURGER KING|KFC|SUBWAY|VAPIANO|L OSTERIA|DOMINOS)\b",
        "Eating out / Restaurants",
        OUT,
    ),
    (r"\b(STARBUCKS|TCHIBO|COFFEE FELLOWS|EINSTEIN KAFFEE)\b", "Eating out / Coffee", OUT),
    # transport
    (
        r"\b(DB VERTRIEB|DB FERNVERKEHR|DB REGIO|DEUTSCHE BAHN|DEUTSCHLANDTICKET|VVS|MVG|MVV|"
        r"BVG|HVV|RMV|VRS|KVV|VBB|VRR|NAH SH)\b",
        "Transport / Public transport",
        OUT,
    ),
    (
        r"\b(ARAL|SHELL|ESSO|JET TANKSTELLE|TOTALENERGIES|AGIP|AVIA|OMV|STAR TANKSTELLE|"
        r"TANKSTELLE)\b",
        "Transport / Fuel",
        OUT,
    ),
    (r"\b(UBER|BOLT|FREE ?NOW)\b", "Transport / Taxi & rides", OUT),
    (r"\b(ADAC|SIXT|SHARE NOW|MILES MOBILITY)\b", "Transport / Car", OUT),
    # housing
    (
        r"\b(STADTWERKE|ENBW|E ?ON|VATTENFALL|EWE|LICHTBLICK|NATURSTROM|OCTOPUS ENERGY|"
        r"POLARSTERN|TIBBER)\b",
        "Housing / Utilities",
        OUT,
    ),
    (
        r"\b(TELEKOM|VODAFONE|TELEFONICA|O2|1 ?& ?1|CONGSTAR|FRAENK|DEUTSCHE GLASFASER)\b",
        "Housing / Internet & phone",
        OUT,
    ),
    # shopping
    (
        r"\b(MEDIA ?MARKT|SATURN|CYBERPORT|NOTEBOOKSBILLIGER|ALTERNATE)\b",
        "Shopping / Electronics",
        OUT,
    ),
    (
        r"\b(H ?& ?M|ZALANDO|PRIMARK|C ?& ?A|ZARA|UNIQLO|DEICHMANN|ABOUT YOU|TK ?MAXX)\b",
        "Shopping / Clothing",
        OUT,
    ),
    (r"\b(AMAZON|AMZN|EBAY|GALERIA|THALIA)\b", "Shopping", OUT),
    # subscriptions
    (
        r"\b(NETFLIX|SPOTIFY|DISNEY ?PLUS|DAZN|PRIME VIDEO|YOUTUBE PREMIUM|WOW TV|JOYN|"
        r"AUDIBLE|DEEZER|TIDAL)\b",
        "Subscriptions / Streaming",
        OUT,
    ),
    (
        r"\b(GITHUB|OPENAI|ANTHROPIC|ADOBE|DROPBOX|JETBRAINS|1PASSWORD|PROTON)\b",
        "Subscriptions / Software",
        OUT,
    ),
    (r"\b(MCFIT|FITX|URBAN SPORTS|EASYFITNESS|CLEVER FIT|JOHN REED)\b", "Health / Sport", OUT),
    # insurance, travel, fees
    (
        r"\b(VERSICHERUNG|ALLIANZ|HUK|DEVK|ERGO|AXA|R ?\+ ?V|GENERALI|DEBEKA|SIGNAL IDUNA|"
        r"TECHNIKER KRANKENKASSE|BARMER|DAK)\b",
        "Insurance",
        OUT,
    ),
    (
        r"\b(LUFTHANSA|RYANAIR|EUROWINGS|CONDOR|EASYJET|BOOKING COM|AIRBNB|FLIXBUS|"
        r"HRS|EXPEDIA)\b",
        "Leisure / Travel",
        OUT,
    ),
    (r"\b(FINANZAMT|BUNDESKASSE)\b", "Fees & taxes / Taxes", OUT),
    (r"\b(RUNDFUNK|BEITRAGSSERVICE)\b", "Fees & taxes / Taxes", OUT),
    (r"\b(ENTGELT|KONTOFUEHRUNG|ABSCHLUSS ENTGELT)\b", "Fees & taxes / Bank fees", OUT),
    # income
    (r"\b(LOHN|GEHALT|BEZUEGE|SALARY)\b", "Income / Salary", IN),
    (r"\b(ERSTATTUNG|GUTSCHRIFT RETOURE|RUECKERSTATTUNG|REFUND)\b", "Income / Refunds", IN),
    (r"\b(ZINSEN|DIVIDENDE|AUSSCHUETTUNG)\b", "Income / Interest & dividends", IN),
]

_COMPILED = [(re.compile(p), cat, d) for p, cat, d in _KNOWN]
_FOLD = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"})


def normalise(text: str) -> str:
    """Upper-case, fold umlauts and accents, turn punctuation into spaces (keeps & and +)."""
    s = text.upper().translate(_FOLD)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9&+]+", " ", s).strip()


def match(text: str, direction: TransactionType) -> str | None:
    """The default category path ("Parent / Child") a merchant text belongs to, if known."""
    s = normalise(text)
    for rx, cat, d in _COMPILED:
        if d == direction and rx.search(s):
            return cat
    return None


def _category_ids(db: Session, user_id: int) -> dict[str, int]:
    cats = db.scalars(select(Category).where(Category.user_id == user_id)).all()
    by_id = {c.id: c for c in cats}
    out: dict[str, int] = {}
    for c in cats:
        parent = by_id.get(c.parent_id) if c.parent_id else None
        out[f"{parent.name} / {c.name}" if parent else c.name] = c.id
    return out


def apply_known(db: Session, user_id: int, txs: Iterable[Transaction]) -> int:
    """Categorise still-uncategorised transactions from well-known merchants."""
    todo = [
        tx
        for tx in txs
        if tx.category_id is None
        and tx.type in (OUT, IN)
        and not (tx.provenance or {}).get("category_id", {}).get("locked")
    ]
    if not todo:
        return 0
    ids: dict[str, int] | None = None
    applied = 0
    for tx in todo:
        cp = counterparty_of(tx)
        cat = match(f"{cp.name if cp else ''} {tx.description or ''}", tx.type)
        if cat is None:
            continue
        if ids is None:
            ids = _category_ids(db, user_id)
        cid = ids.get(cat)
        if cid is None:
            continue
        tx.category_id = cid
        prov = dict(tx.provenance or {})
        prov["category_id"] = {"by": "known", "locked": False}
        tx.provenance = prov
        applied += 1
    return applied
