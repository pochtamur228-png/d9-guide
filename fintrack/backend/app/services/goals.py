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


# ---------------------------------------------------------------- изменение целей

from app.models import Wallet  # noqa: E402
from app.services.ledger import LedgerError, lock_wallets  # noqa: E402


def reserved_on_wallet(db: Session, wallet_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(GoalContribution.amount_minor), 0))
                         .where(GoalContribution.wallet_id == wallet_id)) or 0)


def goal_reserve_on_wallet(db: Session, goal_id: int, wallet_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(GoalContribution.amount_minor), 0))
                         .where(GoalContribution.goal_id == goal_id, GoalContribution.wallet_id == wallet_id)) or 0)


def get_goal(db: Session, goal_id: int, lock: bool = False) -> FinancialGoal:
    q = select(FinancialGoal).where(FinancialGoal.id == goal_id)
    if lock:
        q = q.with_for_update()
    g = db.scalars(q).first()
    if g is None:
        raise LedgerError("goal_not_found", "Цель не найдена", 404)
    return g


def contribute(db: Session, goal_id: int, wallet_id: int, amount_minor: int, note: str = "") -> GoalContribution:
    """Резервирует (amount > 0) или снимает резерв (amount < 0) денег кошелька под цель.

    Деньги не двигаются: это пометка «эта часть остатка — на цель». Инвариант: сумма резервов
    всех целей на кошельке не больше его остатка. Так одни и те же деньги не считаются дважды."""
    if amount_minor == 0:
        raise LedgerError("zero_amount", "Сумма не может быть нулевой")
    g = get_goal(db, goal_id, lock=True)
    if g.status == "archived":
        raise LedgerError("goal_archived", "Цель в архиве")
    w: Wallet = lock_wallets(db, {wallet_id})[wallet_id]
    if not w.is_active:
        raise LedgerError("wallet_archived", f"Кошелёк «{w.name}» в архиве")
    if w.currency != g.currency:
        raise LedgerError("currency_mismatch", f"Цель в {g.currency}, а кошелёк в {w.currency}")
    if amount_minor > 0:
        free = w.current_balance_minor - reserved_on_wallet(db, w.id)
        if amount_minor > free:
            raise LedgerError("not_enough_free", f"На «{w.name}» свободно только {max(free, 0) / 100:.2f}. "
                                                 "Остальное уже отложено на другие цели или кошелёк в минусе.")
    else:
        have = goal_reserve_on_wallet(db, g.id, w.id)
        if -amount_minor > have:
            raise LedgerError("not_enough_reserved", f"На этой цели с «{w.name}» отложено только {have / 100:.2f}")
    c = GoalContribution(goal_id=g.id, wallet_id=w.id, amount_minor=amount_minor, note=(note or "").strip()[:200])
    db.add(c)
    db.flush()
    total = int(db.scalar(select(func.sum(GoalContribution.amount_minor)).where(GoalContribution.goal_id == g.id)))
    if g.status == "active" and total >= g.target_minor:
        g.status = "achieved"
    elif g.status == "achieved" and total < g.target_minor:
        g.status = "active"
    db.flush()
    return c


def archive_goal(db: Session, goal_id: int) -> FinancialGoal:
    """Архив снимает все резервы цели (записями с минусом — история сохраняется)."""
    g = get_goal(db, goal_id, lock=True)
    if g.status == "archived":
        return g
    rows = db.execute(select(GoalContribution.wallet_id, func.sum(GoalContribution.amount_minor))
                      .where(GoalContribution.goal_id == g.id).group_by(GoalContribution.wallet_id)).all()
    for wid, amt in rows:
        if amt:
            db.add(GoalContribution(goal_id=g.id, wallet_id=wid, amount_minor=-int(amt), note="Цель в архиве: резерв снят"))
    g.status = "archived"
    db.flush()
    return g


def wallet_overcommit(db: Session) -> list[dict[str, Any]]:
    """Кошельки, где отложено больше, чем есть (потратили отложенное). Показываем предупреждение."""
    res = []
    rows = db.execute(select(GoalContribution.wallet_id, func.sum(GoalContribution.amount_minor))
                      .group_by(GoalContribution.wallet_id)).all()
    for wid, amt in rows:
        w = db.get(Wallet, wid)
        if w is not None and int(amt or 0) > max(w.current_balance_minor, 0):
            res.append({"wallet_id": w.id, "name": w.name, "reserved_minor": int(amt),
                        "balance_minor": w.current_balance_minor})
    return res
