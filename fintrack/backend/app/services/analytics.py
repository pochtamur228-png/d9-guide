"""Аналитика. Доходы и расходы — только операции income/expense в базовой валюте.
Переводы и корректировки в доходы и расходы не входят никогда (ADR-2, ADR-6)."""
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Category, GoalContribution, Transaction, TransactionEntry, Wallet
from app.money import from_minor
from app.timeutil import Period, Range, period_range, previous_range, today_local


def _base() -> str:
    return get_settings().base_currency


def _local_day(col):
    return cast(func.timezone(get_settings().timezone, col), Date)


def _flows(r: Range):
    """Проводки проведённых income/expense в базовой валюте за период."""
    return (
        select(TransactionEntry, Transaction)
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(
            Transaction.status == "posted",
            Transaction.kind.in_(("income", "expense")),
            TransactionEntry.currency == _base(),
            Transaction.occurred_at >= r.start_dt,
            Transaction.occurred_at < r.end_dt,
        )
    )


def totals(db: Session, r: Range) -> dict[str, int]:
    row = db.execute(
        select(
            func.coalesce(func.sum(case((Transaction.kind == "income", TransactionEntry.amount_minor), else_=0)), 0),
            func.coalesce(func.sum(case((Transaction.kind == "expense", -TransactionEntry.amount_minor), else_=0)), 0),
            func.count(Transaction.id),
        )
        .select_from(TransactionEntry)
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(
            Transaction.status == "posted",
            Transaction.kind.in_(("income", "expense")),
            TransactionEntry.currency == _base(),
            Transaction.occurred_at >= r.start_dt,
            Transaction.occurred_at < r.end_dt,
        )
    ).one()
    adj = db.scalar(
        select(func.coalesce(func.sum(TransactionEntry.amount_minor), 0))
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(
            Transaction.status == "posted", Transaction.kind == "adjustment", TransactionEntry.currency == _base(),
            Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt,
        )
    )
    return {"income": int(row[0]), "expense": int(row[1]), "count": int(row[2]), "adjustments": int(adj or 0)}


def _elapsed_days(r: Range, today: date) -> int:
    if today < r.start:
        return 0
    if today >= r.end:
        return r.days
    return (today - r.start).days + 1


def _pct_change(cur: int, prev: int) -> float | None:
    if prev == 0:
        return None
    return round((cur - prev) * 100 / prev, 1)


def summary(db: Session, period: Period, anchor: date | None = None) -> dict[str, Any]:
    today = today_local()
    anchor = anchor or today
    r = period_range(period, anchor)
    pr = previous_range(period, r)
    t, p = totals(db, r), totals(db, pr)
    net = t["income"] - t["expense"]
    days = _elapsed_days(r, today)

    largest = db.execute(
        select(Transaction.id, TransactionEntry.amount_minor, Transaction.description, Transaction.category_id,
               Transaction.occurred_at)
        .join(TransactionEntry, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", Transaction.kind == "expense", TransactionEntry.currency == _base(),
               Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt)
        .order_by(TransactionEntry.amount_minor.asc(), Transaction.id.asc())
        .limit(1)
    ).first()
    cats = categories(db, period, anchor, "expense")["items"]

    return {
        "period": period,
        "start": r.start.isoformat(),
        "end": (r.end - timedelta(days=1)).isoformat(),
        "currency": _base(),
        "income": from_minor(t["income"]),
        "expense": from_minor(t["expense"]),
        "net": from_minor(net),
        "adjustments": from_minor(t["adjustments"]),
        "transactions_count": t["count"],
        "savings_rate": round(net * 100 / t["income"], 1) if t["income"] > 0 else None,
        "avg_daily_expense": from_minor(t["expense"] // days) if days else None,
        "days_elapsed": days,
        "largest_expense": None if largest is None else {
            "transaction_id": largest[0], "amount": from_minor(-largest[1]), "description": largest[2],
            "category_id": largest[3], "occurred_at": largest[4].isoformat(),
        },
        "top_category": cats[0] if cats else None,
        "previous": {
            "start": pr.start.isoformat(),
            "end": (pr.end - timedelta(days=1)).isoformat(),
            "income": from_minor(p["income"]),
            "expense": from_minor(p["expense"]),
            "net": from_minor(p["income"] - p["expense"]),
            "income_change_pct": _pct_change(t["income"], p["income"]),
            "expense_change_pct": _pct_change(t["expense"], p["expense"]),
        },
    }


def timeseries(db: Session, period: Period, anchor: date | None = None) -> dict[str, Any]:
    anchor = anchor or today_local()
    r = period_range(period, anchor)
    day = _local_day(Transaction.occurred_at)
    bucket = func.date_trunc("month", day) if period == "year" else day
    rows = db.execute(
        select(
            cast(bucket, Date).label("b"),
            func.coalesce(func.sum(case((Transaction.kind == "income", TransactionEntry.amount_minor), else_=0)), 0),
            func.coalesce(func.sum(case((Transaction.kind == "expense", -TransactionEntry.amount_minor), else_=0)), 0),
        )
        .select_from(TransactionEntry)
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", Transaction.kind.in_(("income", "expense")),
               TransactionEntry.currency == _base(),
               Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt)
        .group_by("b")
    ).all()
    by = {row[0]: (int(row[1]), int(row[2])) for row in rows}
    points = []
    if period == "year":
        keys = [date(r.start.year, m, 1) for m in range(1, 13)]
    else:
        keys = [r.start + timedelta(days=i) for i in range(r.days)]
    for k in keys:
        inc, exp = by.get(k, (0, 0))
        points.append({"date": k.isoformat(), "income": from_minor(inc), "expense": from_minor(exp),
                       "net": from_minor(inc - exp)})
    return {"period": period, "bucket": "month" if period == "year" else "day", "currency": _base(),
            "points": points}


def categories(db: Session, period: Period, anchor: date | None = None, kind: str = "expense") -> dict[str, Any]:
    anchor = anchor or today_local()
    r = period_range(period, anchor)
    sign = -1 if kind == "expense" else 1
    rows = db.execute(
        select(Category.id, Category.code, Category.name, Category.icon,
               func.sum(TransactionEntry.amount_minor * sign), func.count(Transaction.id))
        .select_from(TransactionEntry)
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .join(Category, Category.id == Transaction.category_id)
        .where(Transaction.status == "posted", Transaction.kind == kind, TransactionEntry.currency == _base(),
               Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt)
        .group_by(Category.id)
        .order_by(func.sum(TransactionEntry.amount_minor * sign).desc(), Category.id)
    ).all()
    total = sum(int(x[4]) for x in rows)
    items = [{
        "category_id": x[0], "code": x[1], "name": x[2], "icon": x[3], "amount": from_minor(int(x[4])),
        "count": int(x[5]), "share_pct": round(int(x[4]) * 100 / total, 1) if total else 0.0,
    } for x in rows]
    return {"period": period, "kind": kind, "currency": _base(), "total": from_minor(total), "items": items}


def wallets(db: Session, period: Period, anchor: date | None = None) -> dict[str, Any]:
    anchor = anchor or today_local()
    r = period_range(period, anchor)
    rows = db.execute(
        select(
            TransactionEntry.wallet_id,
            func.sum(case((Transaction.kind == "income", TransactionEntry.amount_minor), else_=0)),
            func.sum(case((Transaction.kind == "expense", -TransactionEntry.amount_minor), else_=0)),
            func.sum(case(((Transaction.kind == "transfer") & (TransactionEntry.amount_minor > 0),
                           TransactionEntry.amount_minor), else_=0)),
            func.sum(case(((Transaction.kind == "transfer") & (TransactionEntry.amount_minor < 0),
                           -TransactionEntry.amount_minor), else_=0)),
            func.sum(case((Transaction.kind == "adjustment", TransactionEntry.amount_minor), else_=0)),
        )
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", Transaction.occurred_at >= r.start_dt,
               Transaction.occurred_at < r.end_dt)
        .group_by(TransactionEntry.wallet_id)
    ).all()
    by = {x[0]: [int(v or 0) for v in x[1:]] for x in rows}
    items = []
    for w in db.scalars(select(Wallet).order_by(Wallet.is_active.desc(), Wallet.sort_order, Wallet.id)):
        f = by.get(w.id, [0, 0, 0, 0, 0])
        if not w.is_active and w.id not in by:
            continue
        items.append({
            "wallet_id": w.id, "name": w.name, "type": w.type, "currency": w.currency, "is_active": w.is_active,
            "balance": from_minor(w.current_balance_minor),
            "income": from_minor(f[0]), "expense": from_minor(f[1]),
            "transfers_in": from_minor(f[2]), "transfers_out": from_minor(f[3]), "adjustments": from_minor(f[4]),
        })
    return {"period": period, "items": items}


def balance_dynamics(db: Session, period: Period, anchor: date | None = None) -> dict[str, Any]:
    """Чистый капитал (базовая валюта) на конец каждого дня периода.
    Начальные остатки кошельков считаются существующими с самого начала."""
    anchor = anchor or today_local()
    r = period_range(period, anchor)
    base = _base()
    opening = int(db.scalar(select(func.coalesce(func.sum(Wallet.opening_balance_minor), 0))
                            .where(Wallet.currency == base)) or 0)
    before = int(db.scalar(
        select(func.coalesce(func.sum(TransactionEntry.amount_minor), 0))
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", TransactionEntry.currency == base, Transaction.occurred_at < r.start_dt)
    ) or 0)
    day = _local_day(Transaction.occurred_at)
    rows = dict(db.execute(
        select(day.label("d"), func.sum(TransactionEntry.amount_minor))
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", TransactionEntry.currency == base,
               Transaction.occurred_at >= r.start_dt, Transaction.occurred_at < r.end_dt)
        .group_by("d")
    ).all())
    running = opening + before
    today = today_local()
    points = []
    for i in range(r.days):
        d = r.start + timedelta(days=i)
        if d > today:
            break
        running += int(rows.get(d, 0) or 0)
        points.append({"date": d.isoformat(), "balance": from_minor(running)})
    return {"period": period, "currency": base, "start_balance": from_minor(opening + before), "points": points}


def dashboard(db: Session, period: Period) -> dict[str, Any]:
    base = _base()
    ws = db.scalars(select(Wallet).where(Wallet.is_active).order_by(Wallet.sort_order, Wallet.id)).all()
    by_currency: dict[str, int] = {}
    for w in ws:
        by_currency[w.currency] = by_currency.get(w.currency, 0) + w.current_balance_minor
    # отложено на цели — не больше реального остатка кошелька (если отложенное потратили)
    reserved = 0
    for wid, amt in db.execute(
        select(GoalContribution.wallet_id, func.sum(GoalContribution.amount_minor))
        .join(Wallet, Wallet.id == GoalContribution.wallet_id)
        .where(Wallet.currency == base, Wallet.is_active).group_by(GoalContribution.wallet_id)
    ).all():
        w = db.get(Wallet, wid)
        reserved += min(int(amt or 0), max(w.current_balance_minor, 0))
    total = by_currency.get(base, 0)
    recent = db.scalars(
        select(Transaction).where(Transaction.status == "posted")
        .order_by(Transaction.occurred_at.desc(), Transaction.id.desc()).limit(10)
    ).all()
    return {
        "currency": base,
        "total_balance": from_minor(total),
        "reserved_for_goals": from_minor(reserved),
        "available": from_minor(total - reserved),
        "other_currencies": {c: from_minor(v) for c, v in by_currency.items() if c != base},
        "wallets": [{"id": w.id, "name": w.name, "type": w.type, "currency": w.currency,
                     "balance": from_minor(w.current_balance_minor)} for w in ws],
        "summary": summary(db, period),
        "recent_transaction_ids": [t.id for t in recent],
    }
