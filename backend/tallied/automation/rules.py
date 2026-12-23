"""Rules engine: IF triggers THEN actions, Firefly-style.

A trigger is ``{"field": ..., "op": ..., "value": ...}``:

    fields: description, payee, counterparty_iban, notes, any_text, amount, type, account,
            category, tag, creditor_id, mandate_id, date_day (day of month)
    ops:    contains, not_contains, equals, starts, ends, regex, is_empty, not_empty,
            lt, lte, gt, gte, between (value "10..20")

An action is ``{"type": ..., "value": ...}``:

    set_category (name, "Parent / Child" or id), clear_category, set_budget (id),
    add_tag, remove_tag, set_description, append_notes, mark_reviewed,
    link_subscription (id), transfer_to_account (id of an own account: the booking becomes
    a transfer with it, money going the way it went)

Actions never touch a field the owner locked (see Transaction.provenance).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from tallied.automation import transfers
from tallied.db.models import OWN_ACCOUNT_TYPES, Account, Rule, Transaction
from tallied.domain import ledger

TRIGGER_FIELDS = {
    "description",
    "payee",
    "counterparty_iban",
    "notes",
    "any_text",
    "amount",
    "type",
    "account",
    "category",
    "tag",
    "creditor_id",
    "mandate_id",
    "date_day",
}
TEXT_OPS = {
    "contains",
    "not_contains",
    "equals",
    "starts",
    "ends",
    "regex",
    "is_empty",
    "not_empty",
}
NUM_OPS = {"equals", "lt", "lte", "gt", "gte", "between"}
ACTION_TYPES = {
    "set_category",
    "clear_category",
    "set_budget",
    "add_tag",
    "remove_tag",
    "set_description",
    "append_notes",
    "mark_reviewed",
    "link_subscription",
    transfers.ACTION,
}


class RuleError(ValueError):
    pass


def validate(triggers: list[dict[str, Any]], actions: list[dict[str, Any]]) -> None:
    for t in triggers:
        f, op = t.get("field"), t.get("op")
        if f not in TRIGGER_FIELDS:
            raise RuleError(f"unknown trigger field {f!r}")
        ops = NUM_OPS if f in ("amount", "date_day") else TEXT_OPS
        if op not in ops:
            raise RuleError(f"operator {op!r} not valid for {f}")
        if op == "regex":
            try:
                re.compile(str(t.get("value", "")))
            except re.error as e:
                raise RuleError(f"bad regex: {e}") from e
        if f in ("amount", "date_day") and op != "between":
            _num(t.get("value"))
    for a in actions:
        if a.get("type") not in ACTION_TYPES:
            raise RuleError(f"unknown action {a.get('type')!r}")
        if a["type"] == transfers.ACTION and not str(a.get("value") or "").isdigit():
            raise RuleError("choose the account for the transfer")


def changes_accounts(actions: list[dict[str, Any]]) -> bool:
    """Whether a rule changes the ledger itself, not only annotations."""
    return any(a.get("type") == transfers.ACTION for a in actions)


def _num(v: Any) -> Decimal:
    try:
        return Decimal(str(v).replace(",", "."))
    except InvalidOperation as e:
        raise RuleError(f"not a number: {v!r}") from e


def _counterparty(tx: Transaction):
    if tx.source.type not in OWN_ACCOUNT_TYPES:
        return tx.source
    if tx.destination.type not in OWN_ACCOUNT_TYPES:
        return tx.destination
    return None


def _own(tx: Transaction):
    return tx.source if tx.source.type in OWN_ACCOUNT_TYPES else tx.destination


def _text_value(tx: Transaction, f: str) -> str:
    cp = _counterparty(tx)
    if f == "description":
        return tx.description or ""
    if f == "payee":
        return " ".join(filter(None, [cp.name if cp else "", tx.counterparty_name or ""]))
    if f == "counterparty_iban":
        return tx.counterparty_iban or (cp.iban if cp and cp.iban else "")
    if f == "notes":
        return tx.notes or ""
    if f == "any_text":
        return " ".join(
            filter(None, [tx.description, tx.notes, cp.name if cp else "", tx.counterparty_name])
        )
    if f == "type":
        return tx.type.value
    if f == "account":
        return _own(tx).name
    if f == "category":
        return tx.category.name if tx.category else ""
    if f == "creditor_id":
        return tx.creditor_id or ""
    if f == "mandate_id":
        return tx.mandate_id or ""
    raise RuleError(f)


def trigger_matches(tx: Transaction, t: dict[str, Any]) -> bool:
    f, op, value = t["field"], t["op"], t.get("value")
    if f in ("amount", "date_day"):
        actual = Decimal(tx.amount) if f == "amount" else Decimal(tx.date.day)
        if op == "between":
            lo, _, hi = str(value).partition("..")
            return _num(lo) <= actual <= _num(hi)
        n = _num(value)
        return {
            "equals": actual == n,
            "lt": actual < n,
            "lte": actual <= n,
            "gt": actual > n,
            "gte": actual >= n,
        }[op]
    if f == "tag":
        names = [tg.name.lower() for tg in tx.tags]
        v = str(value or "").lower()
        if op in ("equals", "contains"):
            return v in names
        if op == "not_contains":
            return v not in names
        if op == "is_empty":
            return not names
        if op == "not_empty":
            return bool(names)
        return False
    text = _text_value(tx, f)
    v = str(value or "")
    tl, vl = text.lower(), v.lower()
    match op:
        case "contains":
            return vl in tl
        case "not_contains":
            return vl not in tl
        case "equals":
            return tl == vl
        case "starts":
            return tl.startswith(vl)
        case "ends":
            return tl.endswith(vl)
        case "regex":
            return re.search(v, text, re.I) is not None
        case "is_empty":
            return not text.strip()
        case "not_empty":
            return bool(text.strip())
    return False


def rule_matches(rule: Rule, tx: Transaction) -> bool:
    results = (trigger_matches(tx, t) for t in rule.triggers)
    return all(results) if rule.strict else any(results)


@dataclass
class Outcome:
    changes: dict[str, Any] = field(default_factory=dict)
    skipped_locked: list[str] = field(default_factory=list)


def _locked(tx: Transaction, f: str) -> bool:
    return bool((tx.provenance or {}).get(f, {}).get("locked"))


def _mark(tx: Transaction, f: str, by: str) -> None:
    prov = dict(tx.provenance or {})
    prov[f] = {"by": by, "locked": False}
    tx.provenance = prov


def apply_actions(db: Session, rule: Rule, tx: Transaction, *, dry_run: bool = False) -> Outcome:
    by = f"rule:{rule.id}"
    out = Outcome()
    for a in rule.actions:
        kind, value = a["type"], a.get("value")
        f = {
            "set_category": "category_id",
            "clear_category": "category_id",
            "set_budget": "budget_id",
            "add_tag": "tags",
            "remove_tag": "tags",
            "set_description": "description",
            "append_notes": "notes",
            "mark_reviewed": "reviewed",
            "link_subscription": "subscription_id",
            transfers.ACTION: transfers.FIELD,
        }[kind]
        if _locked(tx, f):
            out.skipped_locked.append(f)
            continue
        if kind == "set_category":
            if str(value).isdigit():
                cat_id = int(str(value))
            else:
                lookup = ledger.find_category if dry_run else ledger.get_or_create_category
                cat = lookup(db, tx.user_id, str(value))
                cat_id = cat.id if cat else None  # None: a preview, and it doesn't exist yet
            if dry_run:
                if cat_id is None or tx.category_id != cat_id:
                    out.changes["category"] = str(value)
                continue
            if tx.category_id != cat_id:
                tx.category_id = cat_id
                _mark(tx, f, by)
                out.changes["category_id"] = cat_id
        elif kind == "clear_category":
            if tx.category_id is not None:
                if not dry_run:
                    tx.category_id = None
                    _mark(tx, f, by)
                out.changes["category_id"] = None
        elif kind in ("set_budget", "link_subscription"):
            target = int(value) if value is not None else None
            if getattr(tx, f) != target:
                if not dry_run:
                    setattr(tx, f, target)
                    _mark(tx, f, by)
                out.changes[f] = target
        elif kind == "add_tag":
            if str(value).lower() not in [t.name.lower() for t in tx.tags]:
                if not dry_run:
                    tx.tags.extend(ledger.get_or_create_tags(db, tx.user_id, [str(value)]))
                    _mark(tx, f, by)
                out.changes.setdefault("add_tags", []).append(str(value))
        elif kind == "remove_tag":
            keep = [t for t in tx.tags if t.name.lower() != str(value).lower()]
            if len(keep) != len(tx.tags):
                if not dry_run:
                    tx.tags = keep
                    _mark(tx, f, by)
                out.changes.setdefault("remove_tags", []).append(str(value))
        elif kind == "set_description":
            if tx.description != str(value):
                if not dry_run:
                    tx.description = str(value)
                    _mark(tx, f, by)
                out.changes["description"] = str(value)
        elif kind == "append_notes":
            if str(value) not in (tx.notes or ""):
                if not dry_run:
                    tx.notes = ((tx.notes + "\n") if tx.notes else "") + str(value)
                    _mark(tx, f, by)
                out.changes["notes"] = str(value)
        elif kind == transfers.ACTION:
            account = db.get(Account, int(str(value)))
            if account is not None and transfers.can_transfer(
                tx, account, transfers.history_start(db, account)
            ):
                if not dry_run:
                    transfers.make_transfer(db, tx, account)
                    _mark(tx, f, by)
                out.changes["transfer_with"] = account.name
        elif kind == "mark_reviewed" and not tx.reviewed:
            if not dry_run:
                tx.reviewed = True
                _mark(tx, f, by)
            out.changes["reviewed"] = True
    return out


def run_rules(
    db: Session, rules: list[Rule], tx: Transaction, *, dry_run: bool = False
) -> dict[int, Outcome]:
    """Apply active rules in order to one transaction. Returns outcomes per matching rule."""
    results: dict[int, Outcome] = {}
    for rule in rules:
        if not rule.active or not rule_matches(rule, tx):
            continue
        outcome = apply_actions(db, rule, tx, dry_run=dry_run)
        results[rule.id] = outcome
        if not dry_run and outcome.changes:
            rule.hits = (rule.hits or 0) + 1
        if rule.stop_processing:
            break
    return results
