from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.common import commit
from app.bot.telegram import get_telegram
from app.db import get_session
from app.models import Transaction, TransactionAuditLog, TransactionEntry
from app.schemas import AuditOut, TransactionIn, TransactionOut, TransactionPage, TransactionUpdate
from app.services import ledger, notifications
from app.services.ledger import LedgerError, TxInput
from app.timeutil import tz

router = APIRouter(prefix="/transactions")


def _notify(tx_ids: list[int]) -> None:
    """После ответа клиенту: крупная трата и пороги бюджета (своя сессия БД)."""
    gen = get_session()
    db = next(gen)
    try:
        notifications.after_transactions(db, get_telegram(), tx_ids)
    except Exception:
        db.rollback()
    finally:
        gen.close()


def _inp(b: TransactionIn) -> TxInput:
    return TxInput(kind=b.kind, amount_minor=b.amount, wallet_id=b.wallet_id, to_wallet_id=b.to_wallet_id,
                   to_amount_minor=b.to_amount, category_id=b.category_id, occurred_at=b.occurred_at,
                   description=b.description)


@router.get("", response_model=TransactionPage)
def list_transactions(
    db: Session = Depends(get_session),
    date_from: date | None = None,
    date_to: date | None = None,
    kind: str | None = Query(default=None, pattern="^(income|expense|transfer|adjustment)$"),
    wallet_id: int | None = None,
    category_id: int | None = None,
    q: str | None = Query(default=None, max_length=100),
    include_voided: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = None,
):
    stmt = select(Transaction).options(selectinload(Transaction.entries))
    if not include_voided:
        stmt = stmt.where(Transaction.status == "posted")
    if date_from:
        stmt = stmt.where(Transaction.occurred_at >= datetime.combine(date_from, time.min, tz()))
    if date_to:
        stmt = stmt.where(Transaction.occurred_at < datetime.combine(date_to + timedelta(days=1), time.min, tz()))
    if kind:
        stmt = stmt.where(Transaction.kind == kind)
    if category_id:
        stmt = stmt.where(Transaction.category_id == category_id)
    if wallet_id:
        stmt = stmt.where(Transaction.id.in_(select(TransactionEntry.transaction_id)
                                             .where(TransactionEntry.wallet_id == wallet_id)))
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(Transaction.description.ilike(like, escape="\\"))
    if before_id:
        anchor = db.get(Transaction, before_id)
        if anchor is not None:
            stmt = stmt.where(or_(Transaction.occurred_at < anchor.occurred_at,
                                  (Transaction.occurred_at == anchor.occurred_at) & (Transaction.id < anchor.id)))
    rows = db.scalars(stmt.order_by(Transaction.occurred_at.desc(), Transaction.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return TransactionPage(items=[TransactionOut.of(t) for t in rows],
                           next_before_id=rows[-1].id if more and rows else None)


@router.post("", response_model=TransactionOut, status_code=201)
def create(body: TransactionIn, background: BackgroundTasks, db: Session = Depends(get_session),
           idempotency_key: str | None = Header(default=None, max_length=100)):
    try:
        tx, _ = ledger.create_transaction(db, _inp(body), source="manual", actor="app",
                                          idempotency_key=idempotency_key)
        commit(db)
    except (LedgerError, IntegrityError) as e:
        # конфликт ключа может всплыть и при flush, и при COMMIT — оба случая = «уже создано другим запросом»
        db.rollback()
        if isinstance(e, LedgerError) and e.code != "integrity_error":
            raise
        if not idempotency_key:
            raise LedgerError("integrity_error", "Операция нарушает правила учёта и не сохранена", 409) from e
        # гонка двух одинаковых запросов: второй находит уже созданную операцию
        existing = db.scalar(select(Transaction.id).where(Transaction.idempotency_key == idempotency_key))
        if existing is None:
            raise
        tx = ledger.load(db, existing)
    background.add_task(_notify, [tx.id])
    return TransactionOut.of(ledger.load(db, tx.id))


@router.get("/{tx_id}", response_model=TransactionOut)
def get_one(tx_id: int, db: Session = Depends(get_session)):
    return TransactionOut.of(ledger.load(db, tx_id))


@router.put("/{tx_id}", response_model=TransactionOut)
def update(tx_id: int, body: TransactionUpdate, background: BackgroundTasks, db: Session = Depends(get_session)):
    ledger.update_transaction(db, tx_id, _inp(body), body.version, actor="app")
    commit(db)
    background.add_task(_notify, [tx_id])
    return TransactionOut.of(ledger.load(db, tx_id))


@router.delete("/{tx_id}", response_model=TransactionOut)
def void(tx_id: int, version: int | None = None, db: Session = Depends(get_session)):
    ledger.void_transaction(db, tx_id, version, actor="app")
    commit(db)
    return TransactionOut.of(ledger.load(db, tx_id))


@router.post("/{tx_id}/restore", response_model=TransactionOut)
def restore(tx_id: int, db: Session = Depends(get_session)):
    ledger.restore_transaction(db, tx_id, actor="app")
    commit(db)
    return TransactionOut.of(ledger.load(db, tx_id))


@router.get("/{tx_id}/audit", response_model=list[AuditOut])
def audit(tx_id: int, db: Session = Depends(get_session)):
    ledger.load(db, tx_id)
    rows = db.scalars(select(TransactionAuditLog).where(TransactionAuditLog.transaction_id == tx_id)
                      .order_by(TransactionAuditLog.id))
    return [AuditOut(id=r.id, action=r.action, actor=r.actor, before=r.before, after=r.after,
                     created_at=r.created_at) for r in rows]
