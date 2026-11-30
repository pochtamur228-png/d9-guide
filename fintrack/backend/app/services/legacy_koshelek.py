"""Перенос данных из «Кошелька» (money/) по JSON из «Настройки → Резервная копия».

Сопоставление описано в docs/03-database.md. Повторный перенос не создаёт дублей:
source='legacy', external_id='koshelek:<id>'.
"""
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Budget, Category, FinancialGoal, GoalContribution, Transaction, Wallet
from app.money import MoneyError, from_minor, to_minor
from app.services.ledger import LedgerError, TxInput, create_transaction, recalc_wallets
from app.services.wallets import create_wallet
from app.timeutil import month_start, today_local

CASH_NAME = "Наличные"
PIGGY_NAME = "Копилка (наличные)"

CATEGORY_MAP = {
    "out": {"food": "food", "transport": "transport", "home": "housing", "phone": "utilities",
            "health": "healthcare", "clothes": "clothing", "fun": "entertainment", "other": "other_expense"},
    "in": {"salary": "salary", "bonus": "salary", "side": "freelance", "giftin": "gifts",
           "debtback": "debt_repayment", "otherin": "other_income", "sell": "other_income"},
}
# Категории Кошелька, которых нет в ТЗ: создаются как пользовательские.
EXTRA_CATEGORIES = {
    "cafe": ("legacy_cafe", "Кафе и перекусы", "expense", "☕"),
    "smoke": ("legacy_smoke", "Сигареты и алкоголь", "expense", "🚬"),
    "self": ("legacy_self", "Уход за собой", "expense", "💇"),
    "gift": ("legacy_gift", "Подарки", "expense", "🎁"),
    "help": ("legacy_help", "Семье и помощь", "expense", "👪"),
    "lend": ("legacy_lend", "Дал в долг", "expense", "🤝"),
    "borrow": ("legacy_borrow", "Взял в долг", "income", "🏦"),
    "__back": ("legacy_reimburse", "Возврат рабочих расходов", "income", "↩️"),
}

MAX_ENTRIES = 50_000


class LegacyError(LedgerError):
    pass


def _amount(v: Any) -> int:
    if isinstance(v, bool) or v is None:
        raise MoneyError("нет суммы")
    if isinstance(v, float):
        v = Decimal(str(v))
    return to_minor(v)


def parse_backup(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise LegacyError("bad_backup", "Это не резервная копия Кошелька: не удалось прочитать JSON") from e
    if not isinstance(data, dict) or not isinstance(data.get("e"), list):
        raise LegacyError("bad_backup", "Это не резервная копия Кошелька: нет списка записей")
    if len(data["e"]) > MAX_ENTRIES:
        raise LegacyError("too_big", "Слишком много записей")
    return data


def _plan(data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Превращает записи в план операций. Возвращает (план, ошибки)."""
    plan: list[dict[str, Any]] = []
    errors: list[str] = []
    entries = sorted((e for e in data["e"] if isinstance(e, dict)), key=lambda e: e["t"] if isinstance(e.get("t"), (int, float)) and not isinstance(e.get("t"), bool) else 0)
    init_used = False
    for i, e in enumerate(entries):
        eid, k, t = e.get("id"), e.get("k"), e.get("t")
        if not eid or k not in ("in", "out", "save", "take", "back", "fix") or not isinstance(t, (int, float)):
            errors.append(f"Запись №{i + 1}: неизвестный формат, пропущена")
            continue
        try:
            when = datetime.fromtimestamp(t / 1000, tz=UTC)
            note = str(e.get("n") or "").strip()
            if k == "fix":
                if e.get("init") and not init_used:
                    init_used = True
                    plan.append({"op": "opening", "id": eid, "amount": _amount(e.get("a", 0)), "at": when})
                    continue
                d = _amount(e.get("d", 0))
                if d != 0:
                    plan.append({"op": "adjustment", "id": eid, "amount": d, "at": when,
                                 "desc": note or "Сверка кошелька (перенос из Кошелька)"})
                continue
            a = _amount(e.get("a"))
            if a <= 0:
                errors.append(f"Запись №{i + 1}: нулевая сумма, пропущена")
                continue
            if k in ("save", "take"):
                plan.append({"op": k, "id": eid, "amount": a, "at": when,
                             "desc": note or ("В копилку" if k == "save" else "Из копилки")})
            elif k == "back":
                plan.append({"op": "income", "id": eid, "amount": a, "at": when, "cat": "__back",
                             "desc": note or "Возврат рабочих расходов"})
            else:
                c = str(e.get("c") or ("other" if k == "out" else "otherin"))
                if e.get("w") and k == "out":
                    note = (note + " [по работе]").strip()
                plan.append({"op": "expense" if k == "out" else "income", "id": eid, "amount": a, "at": when,
                             "cat": c, "desc": note})
        except MoneyError:
            errors.append(f"Запись №{i + 1}: неверная сумма, пропущена")
    return plan, errors


def _category_id(db: Session, kind: str, legacy_code: str) -> int:
    code = CATEGORY_MAP["out" if kind == "expense" else "in"].get(legacy_code)
    if code is None and legacy_code in EXTRA_CATEGORIES:
        code, name, ckind, icon = EXTRA_CATEGORIES[legacy_code]
        if ckind != kind:
            code = None
        else:
            cat = db.scalars(select(Category).where(Category.code == code)).first()
            if cat is None:
                cat = Category(code=code, name=name, kind=kind, icon=icon, is_system=False, sort_order=500)
                db.add(cat)
                db.flush()
            return cat.id
    if code is None:
        code = "other_expense" if kind == "expense" else "other_income"
    return db.scalars(select(Category.id).where(Category.code == code)).one()


def _active_wallet(db: Session, name: str) -> Wallet | None:
    return db.scalars(select(Wallet).where(Wallet.is_active, func.lower(Wallet.name) == name.lower())).first()


def preview(db: Session, raw: str) -> dict[str, Any]:
    data = parse_backup(raw)
    plan, errors = _plan(data)
    existing = set(db.scalars(
        select(Transaction.external_id).where(Transaction.source == "legacy", Transaction.external_id.like("koshelek:%"))
    ).all())
    new = [p for p in plan if p["op"] == "opening" or f"koshelek:{p['id']}" not in existing]
    counts = Counter(p["op"] for p in new)
    dates = [p["at"] for p in plan]
    s = data.get("s") if isinstance(data.get("s"), dict) else {}
    warnings = []
    if _active_wallet(db, CASH_NAME):
        warnings.append(f"Кошелёк «{CASH_NAME}» уже есть: история будет добавлена в него, "
                        "а начальный остаток Кошелька станет корректировкой.")
    already = len(plan) - len(new)
    if already:
        warnings.append(f"{already} записей уже перенесены раньше и будут пропущены.")
    return {
        "total_records": len(data["e"]),
        "to_import": len([p for p in new if p["op"] != "opening"]),
        "already_imported": already,
        "by_kind": {
            "income": counts["income"], "expense": counts["expense"], "to_piggy": counts["save"],
            "from_piggy": counts["take"], "adjustments": counts["adjustment"],
        },
        "opening_balance": next((from_minor(p["amount"]) for p in plan if p["op"] == "opening"), None),
        "date_from": min(dates).isoformat() if dates else None,
        "date_to": max(dates).isoformat() if dates else None,
        "goal": {"name": s.get("goalName") or "Копилка", "target": str(s.get("goal"))} if s.get("goal") else None,
        "monthly_budget": str(s.get("budget")) if s.get("budget") else None,
        "errors": errors[:50],
        "warnings": warnings,
    }


def run(db: Session, raw: str) -> dict[str, Any]:
    """Переносит данные. Вызывающая сторона делает commit (всё или ничего)."""
    data = parse_backup(raw)
    plan, errors = _plan(data)
    cash = _active_wallet(db, CASH_NAME)
    cash_created = cash is None
    if cash is None:
        cash = create_wallet(db, name=CASH_NAME, type="cash", aliases=["нал", "наличные", "наличка", "кэш"])
    piggy = _active_wallet(db, PIGGY_NAME)
    needs_piggy = any(p["op"] in ("save", "take") for p in plan) or bool((data.get("s") or {}).get("goal"))
    if piggy is None and needs_piggy:
        piggy = create_wallet(db, name=PIGGY_NAME, type="savings", aliases=["копилка"])

    had_legacy = db.scalar(select(func.count(Transaction.id)).where(
        Transaction.source == "legacy", Transaction.external_id.like("koshelek:%"))) or 0
    created = skipped = 0
    for p in plan:
        if p["op"] == "opening":
            ext = f"koshelek:{p['id']}"
            if had_legacy and not cash_created:
                skipped += 1  # перенос уже был: начальный остаток учтён тогда
            elif cash_created:
                cash.opening_balance_minor = p["amount"]
                recalc_wallets(db, {cash.id})
            elif p["amount"] != 0:
                _, made = create_transaction(
                    db, TxInput(kind="adjustment", amount_minor=p["amount"], wallet_id=cash.id, occurred_at=p["at"],
                                description="Начальный остаток из Кошелька"),
                    source="legacy", actor="legacy", external_id=ext)
                created += made
                skipped += not made
            continue
        ext = f"koshelek:{p['id']}"
        if p["op"] == "income":
            inp = TxInput(kind="income", amount_minor=p["amount"], wallet_id=cash.id, occurred_at=p["at"],
                          category_id=_category_id(db, "income", p["cat"]), description=p["desc"])
        elif p["op"] == "expense":
            inp = TxInput(kind="expense", amount_minor=p["amount"], wallet_id=cash.id, occurred_at=p["at"],
                          category_id=_category_id(db, "expense", p["cat"]), description=p["desc"])
        elif p["op"] == "save":
            inp = TxInput(kind="transfer", amount_minor=p["amount"], wallet_id=cash.id, to_wallet_id=piggy.id,
                          occurred_at=p["at"], description=p["desc"])
        elif p["op"] == "take":
            inp = TxInput(kind="transfer", amount_minor=p["amount"], wallet_id=piggy.id, to_wallet_id=cash.id,
                          occurred_at=p["at"], description=p["desc"])
        else:
            inp = TxInput(kind="adjustment", amount_minor=p["amount"], wallet_id=cash.id, occurred_at=p["at"],
                          description=p["desc"])
        _, made = create_transaction(db, inp, source="legacy", actor="legacy", external_id=ext)
        created += made
        skipped += not made

    s = data.get("s") if isinstance(data.get("s"), dict) else {}
    goal_id = budget_id = None
    try:
        if s.get("goal") and piggy is not None:
            target = _amount(s["goal"])
            name = (str(s.get("goalName") or "").strip() or "Копилка")[:80]
            if target > 0 and not db.scalar(select(FinancialGoal.id).where(FinancialGoal.name == name)):
                g = FinancialGoal(name=name, target_minor=target)
                db.add(g)
                db.flush()
                db.refresh(piggy)
                reserve = min(max(piggy.current_balance_minor, 0), target)
                if reserve > 0:
                    db.add(GoalContribution(goal_id=g.id, wallet_id=piggy.id, amount_minor=reserve,
                                            note="Перенос из Кошелька"))
                goal_id = g.id
        if s.get("budget"):
            limit = _amount(s["budget"])
            m = month_start(today_local())
            if limit > 0 and not db.scalar(select(Budget.id).where(Budget.month == m, Budget.category_id.is_(None))):
                b = Budget(month=m, category_id=None, limit_minor=limit)
                db.add(b)
                db.flush()
                budget_id = b.id
    except MoneyError:
        errors.append("Цель или лимит в настройках Кошелька не распознаны")
    db.flush()
    return {"created": created, "skipped_existing": skipped, "errors": errors[:50],
            "cash_wallet_id": cash.id, "piggy_wallet_id": piggy.id if piggy else None,
            "goal_id": goal_id, "budget_id": budget_id}
