"""Бюджеты: факт против лимита за месяц (только расходы в базовой валюте)."""
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Budget, Category, Transaction, TransactionEntry
from app.timeutil import Range, month_start, next_month


def spent_by_category(db: Session, month: date) -> dict[int, int]:
    r = Range(month_start(month), next_month(month_start(month)))
    rows = db.execute(
        select(Transaction.category_id, func.sum(-TransactionEntry.amount_minor))
        .join(TransactionEntry, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", Transaction.kind == "expense",
               TransactionEntry.currency == get_settings().base_currency,
               Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt)
        .group_by(Transaction.category_id)
    ).all()
    return {int(c): int(s) for c, s in rows}


def status(db: Session, month: date) -> list[dict[str, Any]]:
    """[{budget_id, category_id (None — общий), name, limit_minor, spent_minor, pct}]"""
    m = month_start(month)
    spent = spent_by_category(db, m)
    out = []
    for b, cat in db.execute(select(Budget, Category).outerjoin(Category, Category.id == Budget.category_id)
                             .where(Budget.month == m).order_by(Budget.category_id.nulls_first())):
        s = sum(spent.values()) if b.category_id is None else spent.get(b.category_id, 0)
        out.append({"budget_id": b.id, "category_id": b.category_id,
                    "name": "Весь месяц" if cat is None else cat.name, "icon": "" if cat is None else cat.icon,
                    "limit_minor": b.limit_minor, "spent_minor": s,
                    "pct": round(s * 100 / b.limit_minor, 1)})
    return out
