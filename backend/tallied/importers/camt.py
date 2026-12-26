"""ISO 20022 camt.052 (intraday, incl. pending) / camt.053 (statement) / camt.054 files."""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal

from lxml import etree  # pyright: ignore[reportAttributeAccessIssue]

from tallied.importers.base import Entry, ImportErrorMessage, Statement, open_zip


def _x(node, path: str) -> str | None:
    """Namespace-agnostic XPath: 'A/B/C' → local-name() steps. Returns stripped text."""
    steps = "/".join(f"*[local-name()='{p}']" for p in path.split("/"))
    found = node.xpath(steps)
    if not found:
        return None
    text = found[0].text if hasattr(found[0], "text") else str(found[0])
    return " ".join(text.split()) if text else None


def _xs(node, path: str):
    steps = "/".join(f"*[local-name()='{p}']" for p in path.split("/"))
    return node.xpath(steps)


def _date(node, path: str) -> date | None:
    v = _x(node, f"{path}/Dt") or (_x(node, f"{path}/DtTm") or "")[:10]
    return date.fromisoformat(v) if v else None


def _original(ntry, txd, *, several: bool) -> str:
    """The entry's XML as the bank sent it; of a batch, only the payment ``txd``."""
    entry = copy.deepcopy(ntry)
    if several:
        ours = ntry.xpath("*[local-name()='NtryDtls']/*[local-name()='TxDtls']").index(txd)
        for i, node in enumerate(_xs(entry, "NtryDtls/TxDtls")):
            if i != ours:
                node.getparent().remove(node)
    entry.tail = None
    etree.indent(entry)
    return etree.tostring(entry, encoding="unicode")


def _creditor_id(party) -> str | None:
    for othr in _xs(party, "Id/PrvtId/Othr"):
        scheme = _x(othr, "SchmeNm/Prtry")
        if scheme in (None, "SEPA"):
            return _x(othr, "Id")
    return None


def _parse_doc(root) -> list[Statement]:
    statements = []
    for stmt in root.xpath(
        "//*[local-name()='Stmt' or local-name()='Rpt' or local-name()='Ntfctn']"
    ):
        iban = _x(stmt, "Acct/Id/IBAN")
        currency = _x(stmt, "Acct/Ccy")
        closing = closing_date = None
        for bal in _xs(stmt, "Bal"):
            if _x(bal, "Tp/CdOrPrtry/Cd") in ("CLBD", "ITBD"):
                amt = Decimal(_x(bal, "Amt") or "0")
                closing = -amt if _x(bal, "CdtDbtInd") == "DBIT" else amt
                closing_date = _date(bal, "Dt")
        entries: list[Entry] = []
        for ntry in _xs(stmt, "Ntry"):
            amt_node = _xs(ntry, "Amt")[0]
            sign = -1 if _x(ntry, "CdtDbtInd") == "DBIT" else 1
            status = _x(ntry, "Sts") or _x(ntry, "Sts/Cd") or _x(ntry, "Sts/Prtry") or ""
            # PDNG, but also FUTR, INFO or a bank's own word: only BOOK is booked. Entries
            # without a status are, as in older statements.
            waiting = status.upper() not in ("", "BOOK", "BOOKED")
            booking = _date(ntry, "BookgDt") or _date(ntry, "ValDt")
            if booking is None:
                continue
            details = _xs(ntry, "NtryDtls/TxDtls") or [None]
            for txd in details:
                if txd is not None and len(details) > 1 and _xs(txd, "Amt"):
                    amount = Decimal(_x(txd, "Amt") or "0")
                    sign_d = -1 if (_x(txd, "CdtDbtInd") or _x(ntry, "CdtDbtInd")) == "DBIT" else 1
                else:
                    amount, sign_d = Decimal(amt_node.text.strip()), sign
                cp_role = "Cdtr" if sign_d < 0 else "Dbtr"
                name = iban_cp = bic = purpose = e2e = mandate = cred = None
                if txd is not None:
                    name = _x(txd, f"RltdPties/{cp_role}/Nm") or _x(
                        txd, f"RltdPties/{cp_role}/Pty/Nm"
                    )
                    iban_cp = _x(txd, f"RltdPties/{cp_role}Acct/Id/IBAN")
                    bic = _x(txd, f"RltdAgts/{cp_role}Agt/FinInstnId/BIC") or _x(
                        txd, f"RltdAgts/{cp_role}Agt/FinInstnId/BICFI"
                    )
                    purpose = " ".join(
                        filter(
                            None,
                            [" ".join((u.text or "").split()) for u in _xs(txd, "RmtInf/Ustrd")],
                        )
                    )
                    e2e = _x(txd, "Refs/EndToEndId")
                    mandate = _x(txd, "Refs/MndtId")
                    for role in ("Cdtr", "UltmtCdtr"):
                        parties = _xs(txd, f"RltdPties/{role}")
                        if parties and (cid := _creditor_id(parties[0])):
                            cred = cid
                            break
                    if not cred:
                        cred = _x(txd, "RltdPties/CdtrSchmeId/Id/PrvtId/Othr/Id")
                entries.append(
                    Entry(
                        booking_date=booking,
                        value_date=_date(ntry, "ValDt"),
                        amount=amount * sign_d,
                        currency=amt_node.get("Ccy") or currency or "EUR",
                        counterparty_name=name,
                        counterparty_iban=iban_cp,
                        counterparty_bic=bic,
                        purpose=purpose or _x(ntry, "AddtlNtryInf") or "",
                        booking_text=_x(ntry, "AddtlNtryInf"),
                        end_to_end_id=e2e,
                        mandate_id=mandate,
                        creditor_id=cred,
                        bank_reference=_x(ntry, "AcctSvcrRef") or _x(ntry, "NtryRef"),
                        pending=waiting,
                        original={"camt": _original(ntry, txd, several=len(details) > 1)},
                        extra={
                            "bank_code": _x(ntry, "BkTxCd/Prtry/Cd"),
                            "bank_status": status if waiting else None,
                        },
                    )
                )
        statements.append(
            Statement(
                entries=entries,
                account_iban=iban,
                currency=currency,
                closing_balance=closing,
                closing_date=closing_date,
            )
        )
    return statements


def parse_camt(data: bytes) -> list[Statement]:
    """Parse one camt XML file, or a ZIP of them (some banks export ZIPs)."""
    docs: list[bytes] = []
    if data[:2] == b"PK":
        with open_zip(data) as z:
            docs = [z.read(n) for n in z.namelist() if n.lower().endswith(".xml")]
        if not docs:
            raise ImportErrorMessage("no camt XML files in this ZIP")
    else:
        docs = [data]
    out: list[Statement] = []
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    for doc in docs:
        try:
            root = etree.fromstring(doc, parser)
        except etree.XMLSyntaxError as e:
            raise ImportErrorMessage(f"invalid XML: {e}") from e
        if "camt.05" not in (root.nsmap.get(None) or "") and not root.xpath(
            "//*[local-name()='Ntry']"
        ):
            raise ImportErrorMessage("this doesn't look like a camt.052/053/054 file")
        out.extend(_parse_doc(root))
    return out
