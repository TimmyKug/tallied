"""Budgets, subscriptions, piggy banks and rules."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from tallied import audit
from tallied.api.deps import Caller, require
from tallied.api.schemas import (
    BudgetIn,
    BudgetOut,
    BudgetStatus,
    PiggyBankIn,
    PiggyBankOut,
    PiggyBankUpdate,
    RuleApply,
    RuleChange,
    RuleIn,
    RuleOut,
    RulePreview,
    RuleSuggestion,
    SubscriptionIn,
    SubscriptionOut,
    SubscriptionUpdate,
)
from tallied.automation import rules as rules_engine
from tallied.automation import transfers
from tallied.automation.subscriptions import cancellation_deadline, detect_and_store, monthly_cost
from tallied.db import get_db
from tallied.db.models import (
    OWN_ACCOUNT_TYPES,
    Budget,
    Category,
    PiggyBank,
    Rule,
    Subscription,
    SubscriptionStatus,
    Transaction,
    TransactionGroup,
    User,
)
from tallied.domain import ledger
from tallied.domain.planning import budget_status, piggy_monthly_needed
from tallied.domain.search import SearchError, build_filter

router = APIRouter(prefix="/api", tags=["planning"])


def _owned(db: Session, model, obj_id: int, caller: Caller):
    obj = db.get(model, obj_id)
    if not obj or obj.user_id != caller.user.id:
        raise HTTPException(404, f"{model.__tablename__.rstrip('s')} not found")
    return obj


# --- budgets ---------------------------------------------------------------------------------


@router.get("/budgets", response_model=list[BudgetStatus])
def list_budgets(
    at: date | None = None, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    today = at or date.today()
    out = []
    for b in db.scalars(
        select(Budget).where(Budget.user_id == caller.user.id).order_by(Budget.name)
    ):
        out.append(BudgetStatus(budget=BudgetOut.model_validate(b), **budget_status(db, b, today)))
    return out


@router.post("/budgets", response_model=BudgetOut, status_code=201)
def create_budget(
    body: BudgetIn,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    b = Budget(user_id=caller.user.id, currency=caller.user.currency, **body.model_dump())
    db.add(b)
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "a budget with this name exists") from e
    return b


@router.put("/budgets/{budget_id}", response_model=BudgetOut)
def update_budget(
    budget_id: int,
    body: BudgetIn,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    b = _owned(db, Budget, budget_id, caller)
    for k, v in body.model_dump().items():
        setattr(b, k, v)
    db.commit()
    return b


@router.delete("/budgets/{budget_id}", status_code=204)
def delete_budget(
    budget_id: int,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    db.delete(_owned(db, Budget, budget_id, caller))
    db.commit()


# --- subscriptions ---------------------------------------------------------------------------


def _sub_out(s: Subscription) -> SubscriptionOut:
    out = SubscriptionOut.model_validate(s)
    out.monthly_cost = monthly_cost(s)
    out.cancellation_deadline = cancellation_deadline(s)
    return out


@router.get("/subscriptions", response_model=list[SubscriptionOut])
def list_subscriptions(
    status: SubscriptionStatus | None = None,
    caller: Caller = Depends(require("read")),
    db: Session = Depends(get_db),
):
    stmt = select(Subscription).where(Subscription.user_id == caller.user.id)
    if status:
        stmt = stmt.where(Subscription.status == status)
    return [_sub_out(s) for s in db.scalars(stmt.order_by(Subscription.next_date.nulls_last()))]


@router.post("/subscriptions", response_model=SubscriptionOut, status_code=201)
def create_subscription(
    body: SubscriptionIn,
    caller: Caller = Depends(require("write:subscriptions")),
    db: Session = Depends(get_db),
):
    s = Subscription(
        user_id=caller.user.id, currency=caller.user.currency, evidence={}, **body.model_dump()
    )
    db.add(s)
    db.commit()
    return _sub_out(s)


@router.post("/subscriptions/detect", response_model=list[SubscriptionOut])
def run_detection(
    caller: Caller = Depends(require("write:subscriptions")), db: Session = Depends(get_db)
):
    created = detect_and_store(db, caller.user.id)
    db.commit()
    return [_sub_out(s) for s in created]


@router.get("/subscriptions/{sub_id}", response_model=SubscriptionOut)
def get_subscription(
    sub_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    return _sub_out(_owned(db, Subscription, sub_id, caller))


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionOut)
def update_subscription(
    sub_id: int,
    body: SubscriptionUpdate,
    caller: Caller = Depends(require("write:subscriptions")),
    db: Session = Depends(get_db),
):
    s = _owned(db, Subscription, sub_id, caller)
    changes = body.model_dump(exclude_unset=True)
    before = {k: getattr(s, k) for k in changes}
    for k, v in changes.items():
        setattr(s, k, v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="subscription",
        object_id=s.id,
        before=before,
        after=changes,
    )
    db.commit()
    return _sub_out(s)


@router.delete("/subscriptions/{sub_id}", status_code=204)
def delete_subscription(
    sub_id: int,
    caller: Caller = Depends(require("write:subscriptions")),
    db: Session = Depends(get_db),
):
    s = _owned(db, Subscription, sub_id, caller)
    db.query(Transaction).filter(Transaction.subscription_id == s.id).update(
        {Transaction.subscription_id: None}
    )
    db.delete(s)
    db.commit()


# --- piggy banks -----------------------------------------------------------------------------


def _piggy_out(p: PiggyBank) -> PiggyBankOut:
    out = PiggyBankOut.model_validate(p)
    out.monthly_needed = piggy_monthly_needed(p, date.today())
    return out


@router.get("/piggy-banks", response_model=list[PiggyBankOut])
def list_piggy_banks(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    return [
        _piggy_out(p)
        for p in db.scalars(
            select(PiggyBank).where(PiggyBank.user_id == caller.user.id).order_by(PiggyBank.name)
        )
    ]


@router.post("/piggy-banks", response_model=PiggyBankOut, status_code=201)
def create_piggy_bank(
    body: PiggyBankIn,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    p = PiggyBank(user_id=caller.user.id, **body.model_dump())
    p.currency = body.currency or caller.user.currency
    db.add(p)
    db.commit()
    return _piggy_out(p)


@router.patch("/piggy-banks/{piggy_id}", response_model=PiggyBankOut)
def update_piggy_bank(
    piggy_id: int,
    body: PiggyBankUpdate,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    p = _owned(db, PiggyBank, piggy_id, caller)
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "currency" and v is None:
            continue
        setattr(p, k, v)
    db.commit()
    return _piggy_out(p)


@router.delete("/piggy-banks/{piggy_id}", status_code=204)
def delete_piggy_bank(
    piggy_id: int,
    caller: Caller = Depends(require("write:budgets")),
    db: Session = Depends(get_db),
):
    db.delete(_owned(db, PiggyBank, piggy_id, caller))
    db.commit()


# --- rules -----------------------------------------------------------------------------------


@router.get("/rules", response_model=list[RuleOut])
def list_rules(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    return db.scalars(
        select(Rule).where(Rule.user_id == caller.user.id).order_by(Rule.group, Rule.order, Rule.id)
    ).all()


def _may_change_accounts(actions: list[dict], caller: Caller) -> None:
    """A rule can't do more than the token it comes from: transfers change the ledger."""
    if rules_engine.changes_accounts(actions) and not caller.allows("write:transactions"):
        raise HTTPException(403, "rules that make transfers need write:transactions")


def _validate_rule(db: Session, body: RuleIn, caller: Caller) -> None:
    try:
        rules_engine.validate(body.triggers, body.actions)
        _may_change_accounts(body.actions, caller)
        for a in body.actions:
            if a["type"] == transfers.ACTION:
                acct = ledger.get_account(db, caller.user.id, int(str(a["value"])))
                if acct.type not in OWN_ACCOUNT_TYPES:
                    raise rules_engine.RuleError("a transfer needs one of your own accounts")
    except (rules_engine.RuleError, ledger.LedgerError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/rules/suggestions", response_model=list[RuleSuggestion])
def rule_suggestions(caller: Caller = Depends(require("read")), db: Session = Depends(get_db)):
    """Rules Tallied would add: accounts of yours that your other accounts pay by name."""
    return [
        RuleSuggestion(
            account_id=s.account.id,
            account_name=s.account.name,
            payee=s.payee,
            count=s.count,
            total=s.total,
            currency=s.account.currency,
            rule=RuleIn(**s.rule()),
        )
        for s in transfers.suggestions(db, caller.user)
    ]


@router.post("/rules/suggestions/{account_id}/dismiss", status_code=204)
def dismiss_rule_suggestion(
    account_id: int, caller: Caller = Depends(require("write:rules")), db: Session = Depends(get_db)
):
    user = db.get(User, caller.user.id)
    assert user is not None
    old = (user.settings or {}).get(transfers.DISMISSED) or []
    user.settings = {
        **(user.settings or {}),
        transfers.DISMISSED: sorted({*old, account_id}),
    }
    db.commit()


@router.post("/rules", response_model=RuleOut, status_code=201)
def create_rule(
    body: RuleIn, caller: Caller = Depends(require("write:rules")), db: Session = Depends(get_db)
):
    _validate_rule(db, body, caller)
    r = Rule(
        user_id=caller.user.id,
        created_by="user" if caller.acts_as_owner else caller.actor,
        **body.model_dump(),
    )
    db.add(r)
    db.flush()
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="rule",
        object_id=r.id,
        after=body.model_dump(),
    )
    db.commit()
    return r


@router.put("/rules/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: int,
    body: RuleIn,
    caller: Caller = Depends(require("write:rules")),
    db: Session = Depends(get_db),
):
    _validate_rule(db, body, caller)
    r = _owned(db, Rule, rule_id, caller)
    before = RuleOut.model_validate(r).model_dump()
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="rule",
        object_id=r.id,
        before=before,
        after=body.model_dump(),
    )
    db.commit()
    return r


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(
    rule_id: int, caller: Caller = Depends(require("write:rules")), db: Session = Depends(get_db)
):
    r = _owned(db, Rule, rule_id, caller)
    db.delete(r)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="rule",
        object_id=rule_id,
        before={"name": r.name},
    )
    db.commit()


def _run_rule(
    db: Session, r: Rule, query: str, caller: Caller, *, dry_run: bool
) -> list[RuleChange]:
    try:
        cond = build_filter(query, caller.user.id)
    except SearchError as e:
        raise HTTPException(422, str(e)) from e
    txs = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == caller.user.id, cond)
        .options(
            selectinload(Transaction.tags),
            selectinload(Transaction.source),
            selectinload(Transaction.destination),
            selectinload(Transaction.refunds),
            selectinload(Transaction.category),
            selectinload(Transaction.group).selectinload(TransactionGroup.splits),
        )
        .order_by(Transaction.date.desc())
        .limit(10000)
    ).all()
    out: list[RuleChange] = []
    for tx in txs:
        if not inspect(tx).persistent:
            continue  # merged into another booking a moment ago
        if not rules_engine.rule_matches(r, tx):
            continue
        category = tx.category.name if tx.category else None
        outcome = rules_engine.apply_actions(db, r, tx, dry_run=dry_run)
        if outcome.changes:
            out.append(
                RuleChange(
                    transaction_id=tx.id,
                    description=tx.description,
                    date=tx.date,
                    amount=tx.amount,
                    category=category,
                    changes=outcome.changes,
                )
            )
    return out


@router.post("/rules/preview", response_model=list[RuleChange])
def preview_rule(
    body: RulePreview,
    caller: Caller = Depends(require("write:rules")),
    db: Session = Depends(get_db),
):
    """What a rule would change in existing transactions, without saving the rule."""
    _validate_rule(db, body.rule, caller)
    r = Rule(user_id=caller.user.id, **body.rule.model_dump())  # never added to the session
    out = _run_rule(db, r, body.query, caller, dry_run=True)
    db.rollback()
    return out


@router.post("/rules/{rule_id}/apply", response_model=list[RuleChange])
def apply_rule(
    rule_id: int,
    body: RuleApply,
    caller: Caller = Depends(require("write:rules")),
    db: Session = Depends(get_db),
):
    """Run one rule over existing transactions (filtered by a search query).

    With dry_run (default) nothing changes; the response previews what would.
    """
    r = _owned(db, Rule, rule_id, caller)
    if not body.dry_run:
        _may_change_accounts(r.actions, caller)
    out = _run_rule(db, r, body.query, caller, dry_run=body.dry_run)
    if not body.dry_run:
        r.hits = (r.hits or 0) + len(out)
        audit.record(
            db,
            user_id=caller.user.id,
            actor=caller.actor,
            action="apply",
            object_type="rule",
            object_id=r.id,
            after={"changed": len(out), "query": body.query},
        )
        db.commit()
    else:
        db.rollback()
    return out


@router.post("/rules/from-transaction/{split_id}", response_model=RuleIn)
def suggest_rule(
    split_id: int, caller: Caller = Depends(require("read")), db: Session = Depends(get_db)
):
    """Pre-fill a rule from a transaction: same payee → its current category."""
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == split_id, Transaction.user_id == caller.user.id)
        .options(
            selectinload(Transaction.source),
            selectinload(Transaction.destination),
            selectinload(Transaction.category),
        )
    )
    if not tx:
        raise HTTPException(404, "transaction not found")
    cp = rules_engine._counterparty(tx)
    triggers = [{"field": "payee", "op": "contains", "value": cp.name if cp else tx.description}]
    if tx.creditor_id:
        triggers = [{"field": "creditor_id", "op": "equals", "value": tx.creditor_id}]
    # By name, as the rule editors list categories.
    parent = (
        db.get(Category, tx.category.parent_id) if tx.category and tx.category.parent_id else None
    )
    category = " / ".join(c.name for c in (parent, tx.category) if c)
    actions = [{"type": "set_category", "value": category}]
    name = f"{cp.name if cp else tx.description[:40]} → {tx.category.name if tx.category else '…'}"
    return RuleIn(name=name, triggers=triggers, actions=actions)
