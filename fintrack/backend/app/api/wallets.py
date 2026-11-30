from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import commit
from app.db import get_session
from app.models import Reconciliation, Wallet
from app.money import from_minor
from app.schemas import ReconcileIn, ReconcileOut, ReconciliationOut, WalletCreate, WalletOut, WalletPatch
from app.services import wallets as svc
from app.services.ledger import LedgerError

router = APIRouter(prefix="/wallets")


def _get(db: Session, wallet_id: int) -> Wallet:
    w = db.get(Wallet, wallet_id)
    if w is None:
        raise LedgerError("wallet_not_found", "Кошелёк не найден", 404)
    return w


@router.get("", response_model=list[WalletOut])
def list_wallets(include_archived: bool = False, db: Session = Depends(get_session)):
    q = select(Wallet).order_by(Wallet.is_active.desc(), Wallet.sort_order, Wallet.id)
    if not include_archived:
        q = q.where(Wallet.is_active)
    return [WalletOut.of(w) for w in db.scalars(q)]


@router.post("", response_model=WalletOut, status_code=201)
def create(body: WalletCreate, db: Session = Depends(get_session)):
    w = svc.create_wallet(db, name=body.name, type=body.type, currency=body.currency,
                          opening_balance_minor=body.opening_balance, aliases=body.aliases, sort_order=body.sort_order)
    commit(db)
    return WalletOut.of(w)


@router.get("/{wallet_id}", response_model=WalletOut)
def get_one(wallet_id: int, db: Session = Depends(get_session)):
    return WalletOut.of(_get(db, wallet_id))


@router.patch("/{wallet_id}", response_model=WalletOut)
def patch(wallet_id: int, body: WalletPatch, db: Session = Depends(get_session)):
    d = body.model_dump(exclude_unset=True)
    if "opening_balance" in d:
        d["opening_balance_minor"] = d.pop("opening_balance")
    w = svc.update_wallet(db, wallet_id, **d)
    commit(db)
    return WalletOut.of(w)


@router.post("/{wallet_id}/archive", response_model=WalletOut)
def archive(wallet_id: int, db: Session = Depends(get_session)):
    w = svc.archive_wallet(db, wallet_id)
    commit(db)
    return WalletOut.of(w)


@router.post("/{wallet_id}/unarchive", response_model=WalletOut)
def unarchive(wallet_id: int, db: Session = Depends(get_session)):
    w = svc.unarchive_wallet(db, wallet_id)
    commit(db)
    return WalletOut.of(w)


@router.post("/{wallet_id}/reconcile", response_model=ReconcileOut)
def reconcile(wallet_id: int, body: ReconcileIn, db: Session = Depends(get_session)):
    r = svc.reconcile(db, wallet_id, body.actual, body.confirm, note=body.note)
    if body.confirm:
        commit(db)
    else:
        db.rollback()
    return ReconcileOut(
        wallet_id=wallet_id, calculated=from_minor(r.calculated_minor), actual=from_minor(r.actual_minor),
        difference=from_minor(r.difference_minor), confirmed=body.confirm,
        reconciliation_id=r.reconciliation.id if r.reconciliation else None,
        adjustment_transaction_id=r.adjustment_id, wallet=WalletOut.of(_get(db, wallet_id)),
    )


@router.get("/{wallet_id}/reconciliations", response_model=list[ReconciliationOut])
def reconciliations(wallet_id: int, db: Session = Depends(get_session)):
    _get(db, wallet_id)
    rows = db.scalars(select(Reconciliation).where(Reconciliation.wallet_id == wallet_id)
                      .order_by(Reconciliation.id.desc()).limit(100))
    return [ReconciliationOut(id=r.id, calculated=from_minor(r.calculated_minor), actual=from_minor(r.actual_minor),
                              difference=from_minor(r.difference_minor),
                              adjustment_transaction_id=r.adjustment_transaction_id, created_at=r.created_at)
            for r in rows]
