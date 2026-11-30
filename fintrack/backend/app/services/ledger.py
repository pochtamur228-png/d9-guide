"""Движок операций: создание, правка, отмена и восстановление с пересчётом остатков и аудитом.

Инварианты (дублируются триггером БД, см. миграцию 0001):
* income — одна проводка «+», expense — одна «−», adjustment — одна любого знака;
* transfer — две проводки по разным кошелькам, в одной валюте сумма = 0;
* остаток кошелька = начальный + Σ проводок проведённых операций (пересчёт заново, не инкремент).
"""
import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Category, Transaction, TransactionAuditLog, TransactionEntry, Wallet
from app.money import from_minor
from app.timeutil import now_local, tz


class LedgerError(Exception):
    def __init__(self, code: str, detail: str, status: int = 422):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status = status


@dataclass
class TxInput:
    kind: str
    amount_minor: int  # для adjustment — со знаком, для остальных > 0
    wallet_id: int
    occurred_at: datetime | None = None
    category_id: int | None = None
    description: str = ""
    to_wallet_id: int | None = None
    to_amount_minor: int | None = None  # только перевод между разными валютами


# ---------------------------------------------------------------- helpers

def snapshot(tx: Transaction) -> dict[str, Any]:
    return {
        "kind": tx.kind,
        "status": tx.status,
        "occurred_at": tx.occurred_at.isoformat() if tx.occurred_at else None,
        "category_id": tx.category_id,
        "description": tx.description,
        "version": tx.version,
        "entries": [
            {"wallet_id": e.wallet_id, "amount_minor": e.amount_minor, "currency": e.currency}
            for e in sorted(tx.entries, key=lambda e: (e.amount_minor > 0, e.wallet_id))
        ],
    }


def _normalize_desc(s: str) -> str:
    return " ".join(s.lower().replace("ё", "е").split())


def fingerprint(occurred_at: datetime, entries: list[tuple[int, int]], description: str) -> str:
    """Отпечаток для поиска дублей при импорте: локальная дата + проводки + описание."""
    day = occurred_at.astimezone(tz()).date().isoformat()
    parts = [day] + [f"{w}:{a}" for w, a in sorted(entries)] + [_normalize_desc(description)]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _audit(db: Session, tx: Transaction, action: str, actor: str, before: dict | None) -> None:
    db.add(TransactionAuditLog(transaction_id=tx.id, action=action, actor=actor, before=before, after=snapshot(tx)))


def lock_wallets(db: Session, ids: set[int]) -> dict[int, Wallet]:
    """Блокируем кошельки в порядке id (без дедлоков)."""
    if not ids:
        return {}
    rows = db.scalars(select(Wallet).where(Wallet.id.in_(sorted(ids))).order_by(Wallet.id).with_for_update()).all()
    found = {w.id: w for w in rows}
    missing = ids - found.keys()
    if missing:
        raise LedgerError("wallet_not_found", "Кошелёк не найден", 404)
    return found


def recalc_wallets(db: Session, ids: set[int]) -> None:
    """Остаток = начальный + Σ проводок проведённых операций. Вызывается под блокировкой."""
    if not ids:
        return
    db.flush()
    sums = dict(db.execute(
        select(TransactionEntry.wallet_id, func.coalesce(func.sum(TransactionEntry.amount_minor), 0))
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(TransactionEntry.wallet_id.in_(ids), Transaction.status == "posted")
        .group_by(TransactionEntry.wallet_id)
    ).all())
    for w in db.scalars(select(Wallet).where(Wallet.id.in_(ids))):
        w.current_balance_minor = w.opening_balance_minor + int(sums.get(w.id, 0))


def _build_entries(
    db: Session, inp: TxInput, allowed_inactive: set[int]
) -> tuple[list[tuple[int, int, str]], set[int]]:
    """Проверяет ввод и возвращает [(wallet_id, amount_minor, currency)] и множество кошельков."""
    if inp.kind not in ("income", "expense", "transfer", "adjustment"):
        raise LedgerError("bad_kind", "Неизвестный вид операции")
    if inp.kind == "adjustment":
        if inp.amount_minor == 0:
            raise LedgerError("zero_amount", "Корректировка не может быть нулевой")
    elif inp.amount_minor <= 0:
        raise LedgerError("bad_amount", "Сумма должна быть больше нуля")

    ids = {inp.wallet_id}
    if inp.kind == "transfer":
        if inp.to_wallet_id is None:
            raise LedgerError("no_target_wallet", "Укажите кошелёк, куда переводите")
        if inp.to_wallet_id == inp.wallet_id:
            raise LedgerError("same_wallet", "Нельзя перевести в тот же кошелёк")
        ids.add(inp.to_wallet_id)
    elif inp.to_wallet_id is not None or inp.to_amount_minor is not None:
        raise LedgerError("unexpected_target", "Кошелёк-получатель указывается только для перевода")

    wallets = lock_wallets(db, ids)
    for w in wallets.values():
        if not w.is_active and w.id not in allowed_inactive:
            raise LedgerError("wallet_archived", f"Кошелёк «{w.name}» в архиве")

    src = wallets[inp.wallet_id]
    if inp.kind == "income":
        return [(src.id, inp.amount_minor, src.currency)], ids
    if inp.kind == "expense":
        return [(src.id, -inp.amount_minor, src.currency)], ids
    if inp.kind == "adjustment":
        return [(src.id, inp.amount_minor, src.currency)], ids

    dst = wallets[inp.to_wallet_id]  # type: ignore[index]
    if src.currency == dst.currency:
        if inp.to_amount_minor not in (None, inp.amount_minor):
            raise LedgerError("bad_to_amount", "В одной валюте сумма зачисления равна сумме списания")
        to_amount = inp.amount_minor
    else:
        if not inp.to_amount_minor or inp.to_amount_minor <= 0:
            raise LedgerError("to_amount_required", f"Укажите, сколько {dst.currency} поступило на «{dst.name}»")
        to_amount = inp.to_amount_minor
    return [(src.id, -inp.amount_minor, src.currency), (dst.id, to_amount, dst.currency)], ids


def _check_category(db: Session, inp: TxInput, allow_archived_id: int | None = None) -> None:
    if inp.kind in ("income", "expense"):
        if inp.category_id is None:
            raise LedgerError("category_required", "Выберите категорию")
        cat = db.get(Category, inp.category_id)
        if cat is None:
            raise LedgerError("category_not_found", "Категория не найдена", 404)
        if cat.kind != inp.kind:
            raise LedgerError("category_kind", "Категория не подходит к виду операции")
        if cat.is_archived and cat.id != allow_archived_id:
            raise LedgerError("category_archived", "Категория в архиве")
    elif inp.category_id is not None:
        raise LedgerError("category_not_allowed", "У переводов и корректировок нет категории")


def _clean_desc(s: str) -> str:
    s = " ".join((s or "").split())
    if len(s) > 500:
        raise LedgerError("description_too_long", "Описание длиннее 500 символов")
    return s


def load(db: Session, tx_id: int, lock: bool = False) -> Transaction:
    q = select(Transaction).options(selectinload(Transaction.entries)).where(Transaction.id == tx_id)
    if lock:
        q = q.with_for_update()
    tx = db.scalars(q).first()
    if tx is None:
        raise LedgerError("not_found", "Операция не найдена", 404)
    return tx


# ---------------------------------------------------------------- public API

def create_transaction(
    db: Session,
    inp: TxInput,
    *,
    source: str = "manual",
    actor: str = "app",
    idempotency_key: str | None = None,
    external_id: str | None = None,
    import_batch_id: int | None = None,
) -> tuple[Transaction, bool]:
    """Создаёт операцию. Возвращает (операция, создана_ли). Коммит — на вызывающей стороне."""
    if idempotency_key:
        existing = db.scalars(select(Transaction).where(Transaction.idempotency_key == idempotency_key)).first()
        if existing is not None:
            return load(db, existing.id), False
    if external_id:
        existing = db.scalars(
            select(Transaction).where(Transaction.source == source, Transaction.external_id == external_id)
        ).first()
        if existing is not None:
            return load(db, existing.id), False

    _check_category(db, inp)
    entries, ids = _build_entries(db, inp, allowed_inactive=set())
    occurred = inp.occurred_at or now_local()
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=tz())
    desc = _clean_desc(inp.description)

    tx = Transaction(
        kind=inp.kind, status="posted", occurred_at=occurred, category_id=inp.category_id,
        description=desc, source=source, external_id=external_id, idempotency_key=idempotency_key,
        import_batch_id=import_batch_id, version=1,
        fingerprint=fingerprint(occurred, [(w, a) for w, a, _ in entries], desc),
    )
    tx.entries = [TransactionEntry(wallet_id=w, amount_minor=a, currency=c) for w, a, c in entries]
    db.add(tx)
    db.flush()
    recalc_wallets(db, ids)
    _audit(db, tx, "create", actor, None)
    db.flush()
    return tx, True


def update_transaction(db: Session, tx_id: int, inp: TxInput, expected_version: int, *, actor: str = "app") -> Transaction:
    tx = load(db, tx_id, lock=True)
    if tx.status != "posted":
        raise LedgerError("voided", "Отменённую операцию нельзя изменить. Сначала восстановите её.", 409)
    if tx.version != expected_version:
        raise LedgerError("version_conflict", "Операция уже изменена в другом месте. Обновите экран.", 409)
    before = snapshot(tx)
    old_wallets = {e.wallet_id for e in tx.entries}

    _check_category(db, inp, allow_archived_id=tx.category_id)
    entries, new_ids = _build_entries(db, inp, allowed_inactive=old_wallets)
    lock_wallets(db, old_wallets | new_ids)
    occurred = inp.occurred_at or tx.occurred_at
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=tz())
    desc = _clean_desc(inp.description)

    tx.kind = inp.kind
    tx.category_id = inp.category_id
    tx.occurred_at = occurred
    tx.description = desc
    tx.fingerprint = fingerprint(occurred, [(w, a) for w, a, _ in entries], desc)
    tx.entries.clear()
    db.flush()
    tx.entries.extend(TransactionEntry(wallet_id=w, amount_minor=a, currency=c) for w, a, c in entries)
    tx.version += 1
    db.flush()
    recalc_wallets(db, old_wallets | new_ids)
    db.refresh(tx)
    if snapshot(tx) | {"version": 0} == before | {"version": 0}:
        # ничего не поменялось — не плодим версии
        tx.version -= 1
        db.flush()
        return tx
    _audit(db, tx, "update", actor, before)
    db.flush()
    return tx


def void_transaction(db: Session, tx_id: int, expected_version: int | None = None, *, actor: str = "app") -> Transaction:
    tx = load(db, tx_id, lock=True)
    if tx.status == "voided":
        return tx  # идемпотентно
    if expected_version is not None and tx.version != expected_version:
        raise LedgerError("version_conflict", "Операция уже изменена в другом месте. Обновите экран.", 409)
    ids = {e.wallet_id for e in tx.entries}
    lock_wallets(db, ids)
    before = snapshot(tx)
    tx.status = "voided"
    tx.voided_at = now_local()
    tx.version += 1
    recalc_wallets(db, ids)
    _audit(db, tx, "void", actor, before)
    db.flush()
    return tx


def restore_transaction(db: Session, tx_id: int, *, actor: str = "app") -> Transaction:
    tx = load(db, tx_id, lock=True)
    if tx.status == "posted":
        return tx
    ids = {e.wallet_id for e in tx.entries}
    wallets = lock_wallets(db, ids)
    for w in wallets.values():
        if not w.is_active:
            raise LedgerError("wallet_archived", f"Кошелёк «{w.name}» в архиве. Сначала верните его из архива.")
    before = snapshot(tx)
    tx.status = "posted"
    tx.voided_at = None
    tx.version += 1
    recalc_wallets(db, ids)
    _audit(db, tx, "restore", actor, before)
    db.flush()
    return tx


def integrity_report(db: Session) -> dict[str, Any]:
    """Сверяет кэш остатков с проводками. Должно быть пусто."""
    sums = dict(db.execute(
        select(TransactionEntry.wallet_id, func.sum(TransactionEntry.amount_minor))
        .join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted")
        .group_by(TransactionEntry.wallet_id)
    ).all())
    mismatches = []
    for w in db.scalars(select(Wallet).order_by(Wallet.id)):
        expected = w.opening_balance_minor + int(sums.get(w.id, 0))
        if expected != w.current_balance_minor:
            mismatches.append({"wallet_id": w.id, "cached": from_minor(w.current_balance_minor),
                               "expected": from_minor(expected)})
    return {"ok": not mismatches, "mismatches": mismatches}
