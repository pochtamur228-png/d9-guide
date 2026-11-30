"""Синхронизация с банком по официальному API. Для провайдеров без доступа — отказ с понятной причиной.

Каждая синхронизация пишется в banking_sync_logs. Операции создаются через общий конвейер импорта
(те же правила дублей, что и для выписок), каждая — в своей точке сохранения: ошибка одной
не отменяет остальные, итог — partial.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import BankingConnection, BankingSyncLog, Wallet
from app.services.ledger import LedgerError
from app.timeutil import now_local
from integrations.banking import import_service, registry
from integrations.banking.models import BankingError, SyncResult


def sync_connection(db: Session, connection_id: int, since: datetime) -> SyncResult:
    conn = db.get(BankingConnection, connection_id)
    if conn is None:
        raise BankingError("Подключение не найдено")
    log = BankingSyncLog(connection_id=conn.id, status="running")
    db.add(log)
    db.flush()
    result = SyncResult()
    try:
        adapter = registry.get(conn.provider)
        if adapter.info.availability != "available":
            raise BankingError(adapter.info.note)
        if conn.status != "active":
            raise BankingError("Подключение не активно: подтвердите доступ в банке заново")
        if conn.wallet_id is None or conn.external_account_ref is None:
            raise BankingError("Счёт банка не сопоставлен с кошельком")
        wallet = db.get(Wallet, conn.wallet_id)
        items = [adapter.normalize(r) for r in adapter.fetch_transactions(conn, conn.external_account_ref, since)]
        items = [i for i in items if i.currency == wallet.currency]
        result.fetched = len(items)
        keys = import_service.assign_keys(wallet.id, items, provider=conn.provider)
        reasons = import_service.duplicate_reasons(db, wallet.id, items, keys)
        for it, key, reason in zip(items, keys, reasons, strict=True):
            if reason:
                result.duplicates += 1
                continue
            kind = "income" if it.amount_minor > 0 else "expense"
            cat = import_service.guess_category(db, kind, it.description) or import_service.fallback_category(db, kind)
            sp = db.begin_nested()
            try:
                import_service.create_for(db, wallet, it, kind=kind, category_id=cat, to_wallet_id=None,
                                          source="banking", batch_id=None, key=key)
                sp.commit()
                result.imported += 1
            except LedgerError as e:
                sp.rollback()
                result.errors.append(e.detail)
        log.status = "partial" if result.errors else "success"
        conn.last_sync_at = now_local()
        conn.last_error = None
    except BankingError as e:
        log.status = "failed"
        log.error = str(e)[:500]
        conn.last_error = str(e)[:500]
        if not e.retryable and conn.status == "active":
            conn.status = "error"
        result.errors.append(str(e))
    log.fetched, log.imported, log.duplicates = result.fetched, result.imported, result.duplicates
    log.finished_at = now_local()
    db.flush()
    return result
