"""Общий конвейер «нормализованные операции → FINTRACK» для выписок и будущих банковских API.

Дубли ищутся в три ступени:
1. тот же ключ уже импортирован (повторная загрузка той же или пересекающейся выписки);
2. точно такая же операция уже записана (тот же кошелёк, день, сумма и описание — например, вручную);
3. похожая: тот же кошелёк, тот же день и та же сумма (описание у банка и у вас разное).
Одинаковые операции внутри одного файла (два кофе по 900 ₸ в один день) различаются по порядковому номеру.
"""
import hashlib
from collections import Counter
from datetime import date

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.bot.parser import CategoryRef, _category
from app.config import get_settings
from app.models import Category, Transaction, TransactionEntry, Wallet
from app.services import ledger
from integrations.banking.models import NormalizedTransaction

REASON_IMPORTED = "Уже импортировано ранее"
REASON_SAME = "Такая операция уже записана"
REASON_SIMILAR = "Похожая операция: та же сумма в тот же день"


def _norm(s: str) -> str:
    return " ".join((s or "").lower().replace("ё", "е").split())


def local_day(item: NormalizedTransaction) -> date:
    from app.timeutil import tz
    return item.occurred_at.astimezone(tz()).date()


def assign_keys(wallet_id: int, items: list[NormalizedTransaction], provider: str | None = None) -> list[str]:
    seen: Counter[tuple] = Counter()
    keys = []
    for it in items:
        if provider and it.external_id:
            keys.append(f"bank:{provider}:{it.external_id}"[:80])
            continue
        base = (wallet_id, local_day(it).isoformat(), it.amount_minor, _norm(it.description))
        seen[base] += 1
        raw = "|".join(map(str, base)) + f"|{seen[base]}"
        keys.append("imp:" + hashlib.sha256(raw.encode()).hexdigest()[:40])
    return keys


def duplicate_reasons(db: Session, wallet_id: int, items: list[NormalizedTransaction], keys: list[str]) -> list[str | None]:
    existing_keys = set(db.scalars(select(Transaction.external_id).where(
        Transaction.source.in_(("import", "banking")), Transaction.external_id.in_(keys))).all()) if keys else set()
    out: list[str | None] = []
    days = {local_day(i) for i in items}
    similar: set[tuple[date, int]] = set()
    if days:
        day = cast(func.timezone(get_settings().timezone, Transaction.occurred_at), Date)
        rows = db.execute(
            select(day, TransactionEntry.amount_minor)
            .join(TransactionEntry, TransactionEntry.transaction_id == Transaction.id)
            .where(Transaction.status == "posted", TransactionEntry.wallet_id == wallet_id,
                   day >= min(days), day <= max(days))
        ).all()
        similar = {(d, int(a)) for d, a in rows}
    for it, key in zip(items, keys, strict=True):
        if key in existing_keys:
            out.append(REASON_IMPORTED)
            continue
        fp = ledger.fingerprint(it.occurred_at, [(wallet_id, it.amount_minor)], " ".join(it.description.split()))
        if db.scalar(select(Transaction.id).where(Transaction.fingerprint == fp, Transaction.status == "posted").limit(1)):
            out.append(REASON_SAME)
        elif (local_day(it), it.amount_minor) in similar:
            out.append(REASON_SIMILAR)
        else:
            out.append(None)
    return out


def guess_category(db: Session, kind: str, description: str) -> int | None:
    cats = [CategoryRef(c.id, c.code, c.name, c.kind) for c in
            db.scalars(select(Category).where(Category.is_archived.is_(False)))]
    _, cid = _category(kind, " " + _norm(description) + " ", cats)
    return cid


def fallback_category(db: Session, kind: str) -> int:
    code = "other_expense" if kind == "expense" else "other_income"
    return db.scalars(select(Category.id).where(Category.code == code)).one()


def create_for(db: Session, wallet: Wallet, item: NormalizedTransaction, *, kind: str, category_id: int | None,
               to_wallet_id: int | None, source: str, batch_id: int | None, key: str) -> tuple[Transaction, bool]:
    """Создаёт операцию из нормализованной записи. kind: income/expense/transfer."""
    amount = abs(item.amount_minor)
    desc = " ".join(item.description.split())[:500]
    if kind == "transfer":
        if to_wallet_id is None:
            raise ledger.LedgerError("no_target_wallet", "Для перевода выберите второй кошелёк")
        src, dst = (wallet.id, to_wallet_id) if item.amount_minor < 0 else (to_wallet_id, wallet.id)
        inp = ledger.TxInput(kind="transfer", amount_minor=amount, wallet_id=src, to_wallet_id=dst,
                             occurred_at=item.occurred_at, description=desc)
    else:
        inp = ledger.TxInput(kind=kind, amount_minor=amount, wallet_id=wallet.id, category_id=category_id,
                             occurred_at=item.occurred_at, description=desc)
    return ledger.create_transaction(db, inp, source=source, actor="import", external_id=key,
                                     import_batch_id=batch_id)
