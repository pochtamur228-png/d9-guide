"""Бюджеты: факт против лимита за месяц (только расходы в базовой валюте)."""
from datetime import date, timedelta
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


def suggestions(db: Session, month: date, months_back: int = 3) -> list[dict[str, Any]]:
    """Предложения лимитов по реальной истории: среднее за последние полные месяцы, где были траты.
    Нет истории — нет предложения (ничего не выдумываем)."""
    m = month_start(month)
    history: dict[int, list[int]] = {}
    for i in range(1, months_back + 1):
        mm = m
        for _ in range(i):
            mm = month_start(mm.replace(day=1) - timedelta(days=1))
        for cid, s in spent_by_category(db, mm).items():
            history.setdefault(cid, []).append(s)
    cats = {c.id: c for c in db.scalars(select(Category).where(Category.kind == "expense"))}
    out = []
    for cid, vals in history.items():
        c = cats.get(cid)
        if c is None or c.is_archived:
            continue
        avg = sum(vals) // len(vals)
        rounded = -(-avg // 100_000) * 100_000  # вверх до 1000 ₸
        out.append({"category_id": cid, "name": c.name, "icon": c.icon, "months": len(vals),
                    "average_minor": avg, "suggested_minor": rounded, "max_minor": max(vals)})
    out.sort(key=lambda x: -x["average_minor"])
    return out
