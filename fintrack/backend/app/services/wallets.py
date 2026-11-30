"""Кошельки: создание, правка, архив, сверка с реальным остатком."""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import GoalContribution, Reconciliation, Wallet
from app.services.ledger import LedgerError, TxInput, create_transaction, lock_wallets, recalc_wallets
from app.timeutil import now_local

FORBIDDEN_ALIAS_CHARS = set("0123456789")


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise LedgerError("name_required", "Введите название кошелька")
    if len(name) > 60:
        raise LedgerError("name_too_long", "Название длиннее 60 символов")
    return name


def _clean_aliases(aliases: list[str]) -> list[str]:
    out: list[str] = []
    for a in aliases:
        a = " ".join(a.lower().replace("ё", "е").split())
        if not a:
            continue
        if len(a) > 40 or any(ch in FORBIDDEN_ALIAS_CHARS for ch in a):
            raise LedgerError("bad_alias", "Псевдоним — слово до 40 букв, без цифр")
        if a not in out:
            out.append(a)
    if len(out) > 20:
        raise LedgerError("too_many_aliases", "Не больше 20 псевдонимов")
    return out


def _ensure_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    q = select(Wallet.id).where(Wallet.is_active, func.lower(Wallet.name) == name.lower())
    if exclude_id is not None:
        q = q.where(Wallet.id != exclude_id)
    if db.scalar(q) is not None:
        raise LedgerError("name_taken", "Кошелёк с таким названием уже есть", 409)


def create_wallet(db: Session, *, name: str, type: str, currency: str = "KZT", opening_balance_minor: int = 0,
                  aliases: list[str] | None = None, sort_order: int = 0) -> Wallet:
    name = _clean_name(name)
    _ensure_unique_name(db, name)
    w = Wallet(name=name, type=type, currency=currency.upper(), opening_balance_minor=opening_balance_minor,
               current_balance_minor=opening_balance_minor, aliases=_clean_aliases(aliases or []),
               sort_order=sort_order)
    db.add(w)
    db.flush()
    return w


def update_wallet(db: Session, wallet_id: int, **changes) -> Wallet:
    w = lock_wallets(db, {wallet_id})[wallet_id]
    if "name" in changes and changes["name"] is not None:
        name = _clean_name(changes["name"])
        if w.is_active:
            _ensure_unique_name(db, name, exclude_id=w.id)
        w.name = name
    if changes.get("type") is not None:
        w.type = changes["type"]
    if changes.get("aliases") is not None:
        w.aliases = _clean_aliases(changes["aliases"])
    if changes.get("sort_order") is not None:
        w.sort_order = changes["sort_order"]
    if changes.get("currency") is not None and changes["currency"].upper() != w.currency:
        raise LedgerError("currency_locked", "Валюту кошелька изменить нельзя. Создайте новый кошелёк.")
    if changes.get("opening_balance_minor") is not None:
        w.opening_balance_minor = changes["opening_balance_minor"]
        recalc_wallets(db, {w.id})
    db.flush()
    return w


def reserved_for_goals(db: Session, wallet_id: int) -> int:
    return int(db.scalar(
        select(func.coalesce(func.sum(GoalContribution.amount_minor), 0)).where(GoalContribution.wallet_id == wallet_id)
    ) or 0)


def archive_wallet(db: Session, wallet_id: int) -> Wallet:
    w = lock_wallets(db, {wallet_id})[wallet_id]
    if not w.is_active:
        return w
    if w.current_balance_minor != 0:
        raise LedgerError(
            "balance_not_zero",
            "В архив можно отправить только кошелёк с нулевым остатком. Сначала переведите деньги или сделайте сверку.",
            409,
        )
    if reserved_for_goals(db, w.id) != 0:
        raise LedgerError("reserved_for_goals", "На этом кошельке есть деньги, отложенные на цели", 409)
    w.is_active = False
    w.archived_at = now_local()
    db.flush()
    return w


def unarchive_wallet(db: Session, wallet_id: int) -> Wallet:
    w = lock_wallets(db, {wallet_id})[wallet_id]
    if w.is_active:
        return w
    _ensure_unique_name(db, w.name)
    w.is_active = True
    w.archived_at = None
    db.flush()
    return w


@dataclass
class ReconcileResult:
    wallet: Wallet
    calculated_minor: int
    actual_minor: int
    difference_minor: int
    reconciliation: Reconciliation | None
    adjustment_id: int | None


def reconcile(db: Session, wallet_id: int, actual_minor: int, confirm: bool, *, actor: str = "app",
              note: str = "") -> ReconcileResult:
    """Без confirm только считает расхождение. С confirm сохраняет сверку и, если есть разница,
    создаёт корректировку. Исторические операции не меняются."""
    w = lock_wallets(db, {wallet_id})[wallet_id]
    if not w.is_active:
        raise LedgerError("wallet_archived", f"Кошелёк «{w.name}» в архиве")
    calculated = w.current_balance_minor
    diff = actual_minor - calculated
    if not confirm:
        return ReconcileResult(w, calculated, actual_minor, diff, None, None)

    adj_id = None
    if diff != 0:
        tx, _ = create_transaction(
            db,
            TxInput(kind="adjustment", amount_minor=diff, wallet_id=w.id,
                    description=note or "Корректировка по сверке"),
            source="manual", actor=actor,
        )
        adj_id = tx.id
    rec = Reconciliation(wallet_id=w.id, calculated_minor=calculated, actual_minor=actual_minor,
                         difference_minor=diff, adjustment_transaction_id=adj_id)
    db.add(rec)
    db.flush()
    db.refresh(w)
    return ReconcileResult(w, calculated, actual_minor, diff, rec, adj_id)
