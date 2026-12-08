"""Learned categorisation: a small multinomial Naive Bayes trained on the user's own data.

Pure Python on purpose: a personal ledger has a few thousand examples, which train in
milliseconds, and it keeps the install free of heavy ML dependencies. Confident
predictions are applied (marked "ml", never locked); weaker ones are stored as a
suggestion in `extra["suggested_category_id"]` for the UI to offer.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from tallied.db.models import OWN_ACCOUNT_TYPES, Transaction

MIN_EXAMPLES = 20
APPLY_THRESHOLD = 0.85
SUGGEST_THRESHOLD = 0.4
_TOKEN = re.compile(r"[a-zäöüß]{3,}", re.I)


def features(tx: Transaction) -> list[str]:
    cp = None
    for acct in (tx.source, tx.destination):
        if acct.type not in OWN_ACCOUNT_TYPES:
            cp = acct
    words: list[str] = []
    if cp is not None:
        words.append(f"cp:{cp.id}")
        words += [f"p:{w.lower()}" for w in _TOKEN.findall(cp.name)]
    words += [f"d:{w.lower()}" for w in _TOKEN.findall(tx.description or "")]
    if tx.creditor_id:
        words.append(f"cred:{tx.creditor_id}")
    amount = float(tx.amount)
    bucket = 0 if amount < 10 else 1 if amount < 50 else 2 if amount < 200 else 3
    words.append(f"amt:{bucket}")
    words.append(f"type:{tx.type.value}")
    return words


@dataclass
class Model:
    class_counts: Counter[int] = field(default_factory=Counter)
    feature_counts: dict[int, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    totals: Counter[int] = field(default_factory=Counter)
    vocab: set[str] = field(default_factory=set)

    @property
    def n(self) -> int:
        return sum(self.class_counts.values())

    def fit(self, examples: Iterable[tuple[list[str], int]]) -> Model:
        for feats, label in examples:
            self.class_counts[label] += 1
            self.feature_counts[label].update(feats)
            self.totals[label] += len(feats)
            self.vocab.update(feats)
        return self

    def predict(self, feats: list[str]) -> tuple[int, float] | None:
        if not self.class_counts:
            return None
        v = len(self.vocab) or 1
        scores: dict[int, float] = {}
        for label, count in self.class_counts.items():
            s = math.log(count / self.n)
            fc, tot = self.feature_counts[label], self.totals[label]
            for f in feats:
                if f in self.vocab:
                    s += math.log((fc[f] + 1) / (tot + v))
            scores[label] = s
        best = max(scores, key=lambda k: scores[k])
        m = max(scores.values())
        z = sum(math.exp(s - m) for s in scores.values())
        return best, math.exp(scores[best] - m) / z


def train(db: Session, user_id: int, limit: int = 5000) -> Model:
    rows = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == user_id, Transaction.category_id.is_not(None))
        .options(selectinload(Transaction.source), selectinload(Transaction.destination))
        .order_by(Transaction.date.desc())
        .limit(limit)
    ).all()
    examples = [
        (features(tx), tx.category_id)
        for tx in rows
        if tx.category_id is not None
        and (tx.provenance or {}).get("category_id", {}).get("by") not in ("ml", "known")
    ]
    return Model().fit(examples)


def suggest_categories(db: Session, user_id: int, txs: list[Transaction]) -> int:
    """Categorise or suggest for uncategorised transactions. Returns how many were applied."""
    if not txs:
        return 0
    model = train(db, user_id)
    if model.n < MIN_EXAMPLES:
        return 0
    applied = 0
    for tx in txs:
        if tx.category_id or (tx.provenance or {}).get("category_id", {}).get("locked"):
            continue
        pred = model.predict(features(tx))
        if not pred:
            continue
        label, p = pred
        if p >= APPLY_THRESHOLD:
            tx.category_id = label
            prov = dict(tx.provenance or {})
            prov["category_id"] = {"by": "ml", "locked": False, "confidence": round(p, 3)}
            tx.provenance = prov
            applied += 1
        elif p >= SUGGEST_THRESHOLD:
            tx.extra = {
                **(tx.extra or {}),
                "suggested_category_id": label,
                "suggested_confidence": round(p, 3),
            }
    return applied
