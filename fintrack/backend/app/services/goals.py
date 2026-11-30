"""Цели: прогресс и рекомендуемый ежемесячный взнос."""
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import FinancialGoal, GoalContribution


def months_between(a: date, b: date) -> int:
    """Сколько месячных взносов осталось сделать до даты b (минимум 1)."""
    return max(1, (b.year - a.year) * 12 + (b.month - a.month) + (1 if b.day >= a.day else 0))


def progress(db: Session, today: date, include_archived: bool = False) -> list[dict[str, Any]]:
    current = dict(db.execute(select(GoalContribution.goal_id, func.sum(GoalContribution.amount_minor))
                              .group_by(GoalContribution.goal_id)).all())
    q = select(FinancialGoal).order_by(FinancialGoal.target_date.nulls_last(), FinancialGoal.id)
    if not include_archived:
        q = q.where(FinancialGoal.status != "archived")
    out = []
    for g in db.scalars(q):
        cur = int(current.get(g.id, 0) or 0)
        left = max(0, g.target_minor - cur)
        monthly = None
        overdue = False
        if g.target_date and left > 0:
            if g.target_date < today:
                overdue = True
            else:
                n = months_between(today, g.target_date)
                monthly = -(-left // n)  # округление вверх до тиына
        out.append({"id": g.id, "name": g.name, "status": g.status, "currency": g.currency,
                    "target_minor": g.target_minor, "current_minor": cur, "left_minor": left,
                    "pct": min(100.0, round(cur * 100 / g.target_minor, 1)), "target_date": g.target_date,
                    "monthly_minor": monthly, "overdue": overdue})
    return out
