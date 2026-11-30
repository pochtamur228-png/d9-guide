from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_session
from app.models import Transaction
from app.schemas import Period, TransactionOut
from app.services import analytics as svc

router = APIRouter()


@router.get("/dashboard")
def dashboard(period: Period = "month", db: Session = Depends(get_session)):
    d = svc.dashboard(db, period)
    ids = d.pop("recent_transaction_ids")
    txs = db.scalars(select(Transaction).options(selectinload(Transaction.entries)).where(Transaction.id.in_(ids))).all()
    by = {t.id: t for t in txs}
    d["recent_transactions"] = [TransactionOut.of(by[i]).model_dump(mode="json") for i in ids]
    return d


@router.get("/analytics/summary")
def summary(period: Period = "month", date: date | None = None, db: Session = Depends(get_session)):
    return svc.summary(db, period, date)


@router.get("/analytics/timeseries")
def timeseries(period: Period = "month", date: date | None = None, db: Session = Depends(get_session)):
    return svc.timeseries(db, period, date)


@router.get("/analytics/categories")
def categories(period: Period = "month", date: date | None = None,
               kind: str = Query(default="expense", pattern="^(income|expense)$"),
               db: Session = Depends(get_session)):
    return svc.categories(db, period, date, kind)


@router.get("/analytics/wallets")
def wallets(period: Period = "month", date: date | None = None, db: Session = Depends(get_session)):
    return svc.wallets(db, period, date)


@router.get("/analytics/balance")
def balance(period: Period = "month", date: date | None = None, db: Session = Depends(get_session)):
    return svc.balance_dynamics(db, period, date)
