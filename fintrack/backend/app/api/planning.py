"""Бюджеты, цели, коуч, индекс дисциплины."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import commit
from app.db import get_session
from app.models import Budget, Category, FinancialGoal, GoalContribution, Wallet
from app.money import from_minor
from app.schemas import Money, Strict
from app.services import budgets as bsvc
from app.services import coach
from app.services import goals as gsvc
from app.services.ledger import LedgerError
from app.timeutil import month_start, today_local

router = APIRouter()
MONTH = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")


def _month(s: str | None) -> date:
    if not s:
        return month_start(today_local())
    y, m = s.split("-")
    return date(int(y), int(m), 1)


# ---------------------------------------------------------------- бюджеты

class BudgetIn(Strict):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    category_id: int | None = None
    limit: Money


class BudgetCopyIn(Strict):
    from_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    to_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


def _budget_item(b: dict) -> dict:
    return {"id": b["budget_id"], "category_id": b["category_id"], "name": b["name"], "icon": b["icon"],
            "limit": from_minor(b["limit_minor"]), "spent": from_minor(b["spent_minor"]),
            "left": from_minor(b["limit_minor"] - b["spent_minor"]), "pct": b["pct"],
            "level": "over" if b["pct"] >= 100 else "danger" if b["pct"] >= 90 else
            "warn" if b["pct"] >= 70 else "ok"}


@router.get("/budgets")
def list_budgets(month: str | None = MONTH, db: Session = Depends(get_session)):
    m = _month(month)
    items = [_budget_item(b) for b in bsvc.status(db, m)]
    spent = bsvc.spent_by_category(db, m)
    budgeted = {i["category_id"] for i in items if i["category_id"]}
    return {"month": m.strftime("%Y-%m"), "items": items,
            "total_spent": from_minor(sum(spent.values())),
            "unbudgeted_spent": from_minor(sum(v for k, v in spent.items() if k not in budgeted))}


@router.put("/budgets")
def upsert_budget(body: BudgetIn, db: Session = Depends(get_session)):
    m = _month(body.month)
    if body.limit <= 0:
        raise LedgerError("bad_limit", "Лимит должен быть больше нуля")
    if body.category_id is not None:
        c = db.get(Category, body.category_id)
        if c is None or c.kind != "expense":
            raise LedgerError("bad_category", "Бюджет ставится только на категорию расходов")
    q = select(Budget).where(Budget.month == m)
    q = q.where(Budget.category_id.is_(None)) if body.category_id is None else \
        q.where(Budget.category_id == body.category_id)
    b = db.scalars(q).first()
    if b is None:
        b = Budget(month=m, category_id=body.category_id, limit_minor=body.limit)
        db.add(b)
    else:
        b.limit_minor = body.limit
    commit(db)
    return list_budgets(body.month, db)


@router.delete("/budgets/{budget_id}")
def delete_budget(budget_id: int, db: Session = Depends(get_session)):
    b = db.get(Budget, budget_id)
    if b is None:
        raise LedgerError("not_found", "Бюджет не найден", 404)
    month = b.month.strftime("%Y-%m")
    db.delete(b)
    commit(db)
    return list_budgets(month, db)


@router.post("/budgets/copy")
def copy_budgets(body: BudgetCopyIn, db: Session = Depends(get_session)):
    src, dst = _month(body.from_month), _month(body.to_month)
    existing = {b.category_id for b in db.scalars(select(Budget).where(Budget.month == dst))}
    copied = 0
    for b in db.scalars(select(Budget).where(Budget.month == src)):
        if b.category_id not in existing:
            db.add(Budget(month=dst, category_id=b.category_id, limit_minor=b.limit_minor, currency=b.currency))
            copied += 1
    commit(db)
    return {"copied": copied, **list_budgets(body.to_month, db)}


@router.get("/budgets/suggestions")
def budget_suggestions(month: str | None = MONTH, db: Session = Depends(get_session)):
    items = bsvc.suggestions(db, _month(month))
    return {"items": [{"category_id": i["category_id"], "name": i["name"], "icon": i["icon"], "months": i["months"],
                       "average": from_minor(i["average_minor"]), "suggested": from_minor(i["suggested_minor"]),
                       "max": from_minor(i["max_minor"])} for i in items],
            "note": "Средние траты за последние полные месяцы, округлено вверх до 1000 ₸." if items else
            "Пока нет истории трат за прошлые месяцы — предложить лимиты не из чего."}


# ---------------------------------------------------------------- цели

class GoalIn(Strict):
    name: str = Field(min_length=1, max_length=80)
    target: Money
    currency: str = Field(default="KZT", pattern="^[A-Z]{3}$")
    target_date: date | None = None


class GoalPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    target: Money | None = None
    target_date: date | None = None
    clear_target_date: bool = False


class ContributionIn(Strict):
    wallet_id: int
    amount: Money  # > 0 — отложить, < 0 — снять резерв
    note: str = Field(default="", max_length=200)


def _goal_out(db: Session, g: dict) -> dict:
    by_wallet = db.execute(select(Wallet.id, Wallet.name, func.sum(GoalContribution.amount_minor))
                           .join(Wallet, Wallet.id == GoalContribution.wallet_id)
                           .where(GoalContribution.goal_id == g["id"]).group_by(Wallet.id)).all()
    return {"id": g["id"], "name": g["name"], "status": g["status"], "currency": g["currency"],
            "target": from_minor(g["target_minor"]), "current": from_minor(g["current_minor"]),
            "left": from_minor(g["left_minor"]), "pct": g["pct"],
            "target_date": g["target_date"].isoformat() if g["target_date"] else None,
            "monthly": from_minor(g["monthly_minor"]) if g["monthly_minor"] else None, "overdue": g["overdue"],
            "wallets": [{"wallet_id": w, "name": n, "amount": from_minor(int(a))} for w, n, a in by_wallet if a]}


def _goals_payload(db: Session, include_archived: bool = False) -> dict:
    items = [_goal_out(db, g) for g in gsvc.progress(db, today_local(), include_archived)]
    return {"items": items, "overcommitted": [
        {"wallet_id": x["wallet_id"], "name": x["name"], "reserved": from_minor(x["reserved_minor"]),
         "balance": from_minor(x["balance_minor"])} for x in gsvc.wallet_overcommit(db)]}


@router.get("/goals")
def list_goals(include_archived: bool = False, db: Session = Depends(get_session)):
    return _goals_payload(db, include_archived)


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, db: Session = Depends(get_session)):
    if body.target <= 0:
        raise LedgerError("bad_target", "Сумма цели должна быть больше нуля")
    if body.target_date and body.target_date <= today_local():
        raise LedgerError("bad_date", "Дата цели должна быть в будущем")
    g = FinancialGoal(name=" ".join(body.name.split()), target_minor=body.target, currency=body.currency,
                      target_date=body.target_date)
    db.add(g)
    commit(db)
    return next(x for x in _goals_payload(db)["items"] if x["id"] == g.id)


@router.patch("/goals/{goal_id}")
def patch_goal(goal_id: int, body: GoalPatch, db: Session = Depends(get_session)):
    g = gsvc.get_goal(db, goal_id, lock=True)
    if body.name is not None:
        g.name = " ".join(body.name.split())
    if body.target is not None:
        if body.target <= 0:
            raise LedgerError("bad_target", "Сумма цели должна быть больше нуля")
        g.target_minor = body.target
    if body.clear_target_date:
        g.target_date = None
    elif body.target_date is not None:
        g.target_date = body.target_date
    if g.status != "archived":
        cur = int(db.scalar(select(func.coalesce(func.sum(GoalContribution.amount_minor), 0))
                            .where(GoalContribution.goal_id == g.id)) or 0)
        g.status = "achieved" if cur >= g.target_minor else "active"
    commit(db)
    return next(x for x in _goals_payload(db, True)["items"] if x["id"] == g.id)


@router.post("/goals/{goal_id}/archive")
def archive_goal(goal_id: int, db: Session = Depends(get_session)):
    gsvc.archive_goal(db, goal_id)
    commit(db)
    return _goals_payload(db)


@router.post("/goals/{goal_id}/contributions")
def add_contribution(goal_id: int, body: ContributionIn, db: Session = Depends(get_session)):
    gsvc.contribute(db, goal_id, body.wallet_id, body.amount, body.note)
    commit(db)
    return next(x for x in _goals_payload(db, True)["items"] if x["id"] == goal_id)


@router.get("/goals/{goal_id}/contributions")
def list_contributions(goal_id: int, db: Session = Depends(get_session)):
    gsvc.get_goal(db, goal_id)
    rows = db.execute(select(GoalContribution, Wallet.name).join(Wallet, Wallet.id == GoalContribution.wallet_id)
                      .where(GoalContribution.goal_id == goal_id).order_by(GoalContribution.id.desc()).limit(200))
    return [{"id": c.id, "wallet_id": c.wallet_id, "wallet": n, "amount": from_minor(c.amount_minor), "note": c.note,
             "created_at": c.created_at.isoformat()} for c, n in rows]


# ---------------------------------------------------------------- коуч и индекс

@router.get("/coach/insights")
def coach_insights(db: Session = Depends(get_session)):
    return coach.insights(db)


@router.get("/score")
def discipline_score(db: Session = Depends(get_session)):
    return coach.score(db)
