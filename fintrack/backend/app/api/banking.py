"""Банковские интеграции: только просмотр. Подключать пока нечего — честно показываем статус."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import BankingConnection
from integrations.banking import registry

router = APIRouter(prefix="/banking")


@router.get("/providers")
def providers():
    return [{"code": p.code, "name": p.name, "country": p.country, "availability": p.availability, "note": p.note}
            for p in registry.providers()]


@router.get("/connections")
def connections(db: Session = Depends(get_session)):
    return [{"id": c.id, "provider": c.provider, "display_name": c.display_name, "status": c.status,
             "wallet_id": c.wallet_id, "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
             "last_error": c.last_error} for c in db.scalars(select(BankingConnection).order_by(BankingConnection.id))]
