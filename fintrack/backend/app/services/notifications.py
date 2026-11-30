"""Уведомления владельцу. Без дублей: (kind, period_key) уникален в таблице notifications.

Порядок: сначала строка вставляется и коммитится (ON CONFLICT DO NOTHING), потом сообщение уходит.
Если процесс упадёт между этими шагами, уведомление потеряется, но не продублируется.
"""
import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.bot.telegram import TelegramAPI
from app.config import get_settings
from app.models import BotPendingAction, Notification, OwnerSettings, Transaction
from app.services import analytics, budgets, goals
from app.services.fmt import MONTHS_GEN, MONTHS_NOM, esc, money
from app.money import to_minor
from app.timeutil import month_start, now_local, period_range

log = logging.getLogger("fintrack.notify")
BUDGET_THRESHOLDS = (70, 90, 100)


def _chat_id(s: OwnerSettings) -> int:
    return s.notify_chat_id or get_settings().owner_telegram_id


def _claim(db: Session, kind: str, key: str, status: str = "pending", payload: dict | None = None) -> int | None:
    """Резервирует уведомление. None — уже было."""
    res = db.execute(
        insert(Notification).values(kind=kind, period_key=key, status=status, payload=payload or {},
                                    scheduled_for=now_local())
        .on_conflict_do_nothing(index_elements=["kind", "period_key"]).returning(Notification.id)
    ).scalar()
    db.commit()
    return res


def deliver(db: Session, tg: TelegramAPI, kind: str, key: str, text: str, payload: dict | None = None) -> bool:
    nid = _claim(db, kind, key, payload=payload)
    if nid is None:
        return False
    s = db.get(OwnerSettings, 1)
    ok = tg.call("sendMessage", chat_id=_chat_id(s), text=text, parse_mode="HTML",
                 disable_web_page_preview=True) is not None
    n = db.get(Notification, nid)
    n.status = "sent" if ok else "failed"
    n.sent_at = now_local() if ok else None
    n.error = None if ok else "telegram error"
    db.commit()
    return ok


# ---------------------------------------------------------------- сразу после операции

def after_transactions(db: Session, tg: TelegramAPI, tx_ids: list[int]) -> None:
    """Крупная трата и пороги бюджета. Вызывается после COMMIT операций."""
    s = db.get(OwnerSettings, 1)
    base = get_settings().base_currency
    months: set[date] = set()
    for tx_id in tx_ids:
        tx = db.get(Transaction, tx_id)
        if tx is None or tx.kind != "expense" or tx.status != "posted":
            continue
        e = tx.entries[0]
        if e.currency != base:
            continue
        months.add(month_start(tx.occurred_at.astimezone(now_local().tzinfo).date()))
        if s.notify_large_expense and -e.amount_minor >= s.large_expense_threshold_minor:
            deliver(db, tg, "large_expense", f"tx:{tx.id}",
                    f"⚠️ <b>Крупная трата</b>: {money(-e.amount_minor)}"
                    + (f" — {esc(tx.description)}" if tx.description else "")
                    + f"\nПорог уведомления: {money(s.large_expense_threshold_minor)} (меняется в настройках).")
    if s.notify_budget:
        for m in months:
            check_budgets(db, tg, m)


def check_budgets(db: Session, tg: TelegramAPI, month: date) -> None:
    for b in budgets.status(db, month):
        crossed = [t for t in BUDGET_THRESHOLDS if b["pct"] >= t]
        if not crossed:
            continue
        top = crossed[-1]
        for t in crossed[:-1]:  # промежуточные пороги не шлём задним числом
            _claim(db, "budget", f"{b['budget_id']}:{t}", status="skipped")
        left = b["limit_minor"] - b["spent_minor"]
        head = {70: "🟡 Бюджет на 70%", 90: "🟠 Бюджет на 90%", 100: "🔴 Бюджет исчерпан"}[top]
        tail = f"Осталось {money(left)}." if left > 0 else f"Перерасход {money(-left)}."
        deliver(db, tg, "budget", f"{b['budget_id']}:{top}",
                f"{head}: <b>{esc(b['icon'] + ' ' if b['icon'] else '')}{esc(b['name'])}</b>\n"
                f"Потрачено {money(b['spent_minor'])} из {money(b['limit_minor'])} ({b['pct']:g}%). {tail}")


# ---------------------------------------------------------------- по расписанию

def _m(amount: str, signed: bool = False) -> str:
    return money(to_minor(amount), signed=signed)


def summary_text(title: str, sm: dict[str, Any], cats: list[dict[str, Any]]) -> str:
    lines = [f"<b>{title}</b>", f"Доходы: {_m(sm['income'])}", f"Расходы: {_m(sm['expense'])}",
             f"Итог: {_m(sm['net'], True)}"]
    if sm.get("savings_rate") is not None:
        lines.append(f"Норма сбережений: {sm['savings_rate']:g}%")
    if cats:
        lines.append("")
        lines.append("Больше всего ушло на:")
        for c in cats[:3]:
            lines.append(f"• {esc(c['icon'])} {esc(c['name'])} — {_m(c['amount'])} ({c['share_pct']:g}%)")
    return "\n".join(lines)


def run_scheduled(db: Session, tg: TelegramAPI, now: datetime | None = None) -> list[str]:
    """Проверяет, что пора отправить. Безопасно вызывать хоть каждую минуту."""
    now = now or now_local()
    today = now.date()
    s = db.get(OwnerSettings, 1)
    sent: list[str] = []

    # просроченные черновики бота
    for p in db.scalars(select(BotPendingAction).where(BotPendingAction.status == "pending",
                                                       BotPendingAction.expires_at < now)):
        p.status = "expired"
    db.commit()

    if s.notify_daily and now.time() >= s.daily_summary_time:
        sm = analytics.summary(db, "day", today)
        if sm["transactions_count"] == 0:
            text = "📝 Сегодня операций не записано. Если были траты, запишите их, пока помните."
        else:
            text = summary_text(f"Итоги дня, {today.day} {MONTHS_GEN[today.month - 1]}", sm,
                                 analytics.categories(db, "day", today)["items"])
        if deliver(db, tg, "daily", today.isoformat(), text):
            sent.append("daily")

    if now.hour >= 9:
        if s.notify_weekly and today.weekday() == 0:
            prev = today - timedelta(days=7)
            r = period_range("week", prev)
            sm = analytics.summary(db, "week", prev)
            key = f"{r.start.isocalendar().year}-W{r.start.isocalendar().week:02d}"
            if sm["transactions_count"] == 0:
                _claim(db, "weekly", key, status="skipped")
            elif deliver(db, tg, "weekly", key, summary_text(
                    f"Неделя {r.start.strftime('%d.%m')}–{(r.end - timedelta(days=1)).strftime('%d.%m')}", sm,
                    analytics.categories(db, "week", prev)["items"])):
                sent.append("weekly")

        if today.day == 1:
            prev = today - timedelta(days=1)
            key = prev.strftime("%Y-%m")
            if s.notify_monthly:
                sm = analytics.summary(db, "month", prev)
                if sm["transactions_count"] == 0:
                    _claim(db, "monthly", key, status="skipped")
                elif deliver(db, tg, "monthly", key, summary_text(
                        f"{MONTHS_NOM[prev.month - 1]} {prev.year}: итоги месяца", sm,
                        analytics.categories(db, "month", prev)["items"])):
                    sent.append("monthly")
            if s.notify_goals:
                gs = [g for g in goals.progress(db, today) if g["status"] == "active" and g["left_minor"] > 0]
                if gs:
                    lines = ["🎯 <b>Цели: новый месяц</b>"]
                    for g in gs:
                        line = f"• {esc(g['name'])}: {money(g['current_minor'])} из {money(g['target_minor'])}"
                        if g["monthly_minor"]:
                            line += f", в этом месяце отложить {money(g['monthly_minor'])}"
                        elif g["overdue"]:
                            line += ", срок прошёл: обновите дату или сумму"
                        lines.append(line)
                    if deliver(db, tg, "goals", today.strftime("%Y-%m"), "\n".join(lines)):
                        sent.append("goals")
    return sent
