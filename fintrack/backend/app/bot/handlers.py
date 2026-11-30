"""Обработка обновлений Telegram: команды, ввод фразой, уточнение, подтверждение.

Правила:
* работаем только с владельцем (FINTRACK_OWNER_TELEGRAM_ID) и только в личном чате;
* ничего не записываем без кнопки «Сохранить»;
* не хватает данных — один уточняющий вопрос за раз;
* двойное нажатие «Сохранить» не создаёт дублей (Idempotency-Key = bot:<черновик>:<n>).
"""
import logging
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.parser import CategoryRef, Draft, WalletRef, parse
from app.bot.telegram import TelegramAPI
from app.config import get_settings
from app.models import BotPendingAction, Category, OwnerSettings, Transaction, Wallet
from app.money import MoneyError, to_minor
from app.services import analytics, budgets, goals, ledger, notifications
from app.services.fmt import MONTHS_GEN, MONTHS_NOM, esc, money, plural
from app.services.ledger import LedgerError, TxInput
from app.timeutil import now_local, today_local, tz

log = logging.getLogger("fintrack.bot")
PENDING_TTL = timedelta(hours=24)
KIND_ICON = {"income": "➕", "expense": "➖", "transfer": "🔁"}
KIND_NAME = {"income": "Доход", "expense": "Расход", "transfer": "Перевод"}

HELP = (
    "<b>FINTRACK</b> — личный учёт финансов.\n\n"
    "Пишите операции обычной фразой:\n"
    "• <i>Купил продукты на 4500 тенге с Kaspi</i>\n"
    "• <i>Получил зарплату 300000</i>\n"
    "• <i>Перевёл 20000 с Kaspi на наличные</i>\n"
    "• <i>Заправил машину на 8000 наличными</i>\n"
    "• <i>вчера 2к обед, 1500 такси</i> — две записи сразу\n\n"
    "Перед сохранением я всегда показываю, что понял. Если чего-то не хватает, спрошу.\n\n"
    "Команды:\n"
    "/balance — остатки по кошелькам\n"
    "/add — добавить операцию\n"
    "/report — отчёт (можно: /report неделя, /report год)\n"
    "/goals — цели и сколько откладывать\n"
    "/help — эта справка"
)

_seen_updates: OrderedDict[int, None] = OrderedDict()


def _seen(update_id: int | None) -> bool:
    """Telegram повторяет обновление, если не получил ответ. Повтор не обрабатываем."""
    if update_id is None:
        return False
    if update_id in _seen_updates:
        return True
    _seen_updates[update_id] = None
    while len(_seen_updates) > 2000:
        _seen_updates.popitem(last=False)
    return False


# ---------------------------------------------------------------- данные

def _wallets(db: Session) -> list[Wallet]:
    return list(db.scalars(select(Wallet).where(Wallet.is_active).order_by(Wallet.sort_order, Wallet.id)))


def _categories(db: Session, kind: str | None = None) -> list[Category]:
    q = select(Category).where(Category.is_archived.is_(False)).order_by(Category.sort_order, Category.id)
    if kind:
        q = q.where(Category.kind == kind)
    return list(db.scalars(q))


def _draft_to_json(d: Draft) -> dict[str, Any]:
    return {"amount": str(d.amount) if d.amount is not None else None, "kind": d.kind,
            "category_id": d.category_id, "wallet_id": d.wallet_id, "to_wallet_id": d.to_wallet_id,
            "on_date": d.on_date.isoformat() if d.on_date else None, "description": d.description}


def _draft_from_json(j: dict[str, Any]) -> Draft:
    from datetime import date as _date

    return Draft(amount=Decimal(j["amount"]) if j.get("amount") else None, kind=j.get("kind"),
                 category_id=j.get("category_id"), wallet_id=j.get("wallet_id"), to_wallet_id=j.get("to_wallet_id"),
                 on_date=_date.fromisoformat(j["on_date"]) if j.get("on_date") else None,
                 description=j.get("description") or "")


def _drafts(p: BotPendingAction) -> list[Draft]:
    return [_draft_from_json(x) for x in p.payload.get("drafts", [])]


def _save_drafts(p: BotPendingAction, drafts: list[Draft], **extra: Any) -> None:
    p.payload = {**{k: v for k, v in p.payload.items() if k != "drafts"}, **extra,
                 "drafts": [_draft_to_json(d) for d in drafts]}


def _occurred(d: Draft) -> datetime:
    now = now_local()
    return now if d.on_date is None or d.on_date == now.date() else datetime.combine(d.on_date, now.time(), tz())


def _date_label(d: Draft) -> str:
    t = today_local()
    if d.on_date is None or d.on_date == t:
        return "сегодня"
    if d.on_date == t - timedelta(days=1):
        return "вчера"
    return f"{d.on_date.day} {MONTHS_GEN[d.on_date.month - 1]}"


# ---------------------------------------------------------------- отправка

def _send(tg: TelegramAPI, chat_id: int, text: str, kb: list[list[dict]] | None = None) -> int | None:
    res = tg.call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True,
                  reply_markup={"inline_keyboard": kb} if kb else None)
    return res.get("message_id") if isinstance(res, dict) else None


def _edit(tg: TelegramAPI, chat_id: int, message_id: int, text: str, kb: list[list[dict]] | None = None) -> None:
    tg.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text, parse_mode="HTML",
            disable_web_page_preview=True, reply_markup={"inline_keyboard": kb or []})


def _show(db: Session, tg: TelegramAPI, p: BotPendingAction, text: str, kb: list[list[dict]] | None) -> None:
    if p.message_id:
        _edit(tg, p.chat_id, p.message_id, text, kb)
    else:
        p.message_id = _send(tg, p.chat_id, text, kb)
    db.commit()


def _btn(text: str, action: str, p: BotPendingAction, arg: Any = "") -> dict[str, str]:
    return {"text": text, "callback_data": f"{action}:{p.id.hex}:{arg}"}


def _grid(buttons: list[dict], cols: int = 2) -> list[list[dict]]:
    return [buttons[i:i + cols] for i in range(0, len(buttons), cols)]


# ---------------------------------------------------------------- черновик: вопрос или предпросмотр

def _describe(d: Draft, wallets: dict[int, Wallet], cats: dict[int, Category]) -> str:
    amt = to_minor(d.amount) if d.amount is not None else 0
    src = wallets.get(d.wallet_id) if d.wallet_id else None
    cur = src.currency if src else get_settings().base_currency
    head = f"{KIND_ICON.get(d.kind, '•')} <b>{KIND_NAME.get(d.kind, '?')} {money(amt, cur)}</b>"
    lines = [head]
    if d.kind == "transfer":
        dst = wallets.get(d.to_wallet_id) if d.to_wallet_id else None
        lines.append(f"{esc(src.name) if src else '?'} → {esc(dst.name) if dst else '?'} · {_date_label(d)}")
    else:
        c = cats.get(d.category_id) if d.category_id else None
        lines.append(f"{esc(c.icon) + ' ' if c and c.icon else ''}{esc(c.name) if c else '?'} · "
                     f"{esc(src.name) if src else '?'} · {_date_label(d)}")
    if d.description:
        lines.append(f"📝 {esc(d.description)}")
    return "\n".join(lines)


def _possible_duplicate(db: Session, d: Draft) -> bool:
    """Такая же операция уже записана в этот день?"""
    try:
        entries = []
        if d.kind == "income":
            entries = [(d.wallet_id, to_minor(d.amount))]
        elif d.kind == "expense":
            entries = [(d.wallet_id, -to_minor(d.amount))]
        elif d.kind == "transfer":
            entries = [(d.wallet_id, -to_minor(d.amount)), (d.to_wallet_id, to_minor(d.amount))]
        fp = ledger.fingerprint(_occurred(d), entries, d.description)
    except (MoneyError, TypeError):
        return False
    return db.scalar(select(Transaction.id).where(Transaction.fingerprint == fp,
                                                  Transaction.status == "posted").limit(1)) is not None


def advance(db: Session, tg: TelegramAPI, p: BotPendingAction) -> None:
    """Задаёт следующий вопрос или показывает предпросмотр."""
    drafts = _drafts(p)
    ws = {w.id: w for w in _wallets(db)}
    cats = {c.id: c for c in _categories(db)}

    # если активный кошелёк один — он и есть (это не догадка, выбора нет)
    if len(ws) == 1:
        only = next(iter(ws))
        for d in drafts:
            if d.kind != "transfer" and d.wallet_id is None:
                d.wallet_id = only
    if not ws:
        p.status = "cancelled"
        _show(db, tg, p, "Сначала создайте кошелёк в приложении FINTRACK (кнопка меню слева от поля ввода).", None)
        return

    for i, d in enumerate(drafts):
        miss = d.missing()
        if miss is None:
            continue
        label = f"«{esc(d.description)}»" if d.description else ""
        amount = money(to_minor(d.amount)) if d.amount else ""
        what = " ".join(x for x in (label, amount) if x)
        if miss == "amount":
            _save_drafts(p, drafts, await_amount=i)
            _show(db, tg, p, f"Сколько? Напишите сумму{' для ' + what if what else ''}.",
                  [[_btn("❌ Отмена", "no", p)]])
            return
        if miss == "category":
            options = [c for c in cats.values() if c.kind == d.kind]
            kb = _grid([_btn(f"{c.icon} {c.name}".strip(), "c", p, f"{i}.{c.id}") for c in options])
            kb.append([_btn("❌ Отмена", "no", p)])
            _save_drafts(p, drafts)
            _show(db, tg, p, f"Какая категория{' для ' + what if what else ''}?", kb)
            return
        if miss in ("wallet", "to_wallet"):
            exclude = d.wallet_id if miss == "to_wallet" else None
            options = [w for w in ws.values() if w.id != exclude]
            q = {"income": "На какой кошелёк пришли деньги", "expense": "С какого кошелька оплата",
                 "transfer": "Откуда переводите" if miss == "wallet" else "Куда переводите"}[d.kind]
            act = "w" if miss == "wallet" else "tw"
            kb = _grid([_btn(w.name, act, p, f"{i}.{w.id}") for w in options])
            kb.append([_btn("❌ Отмена", "no", p)])
            _save_drafts(p, drafts)
            _show(db, tg, p, f"{q}{' — ' + what if what else ''}?", kb)
            return

    _save_drafts(p, drafts, await_amount=None)
    parts = [_describe(d, ws, cats) for d in drafts]
    dup = any(_possible_duplicate(db, d) for d in drafts)
    n = len(drafts)
    text = ("Проверьте запись:\n\n" if n == 1 else f"Проверьте {n} {plural(n, 'запись', 'записи', 'записей')}:\n\n")
    text += "\n\n".join(parts)
    if dup:
        text += "\n\n⚠️ Похожая запись за этот день уже есть. Не дубль?"
    kb = [[_btn("✅ Сохранить", "ok", p), _btn("❌ Отмена", "no", p)]]
    if n == 1:
        row = [_btn("💳 Кошелёк", "ew", p, 0)]
        if drafts[0].kind in ("income", "expense"):
            row.append(_btn("🏷 Категория", "ec", p, 0))
        kb.append(row)
    _show(db, tg, p, text, kb)


# ---------------------------------------------------------------- команды

def _ensure_chat(db: Session, chat_id: int) -> None:
    s = db.get(OwnerSettings, 1)
    if s.notify_chat_id != chat_id:
        s.notify_chat_id = chat_id
        db.commit()


def cmd_start(db: Session, tg: TelegramAPI, chat_id: int) -> None:
    _ensure_chat(db, chat_id)
    url = get_settings().mini_app_url
    kb = [[{"text": "📊 Открыть FINTRACK", "web_app": {"url": url}}]] if url else None
    _send(tg, chat_id, "Привет! Это ваш личный FINTRACK.\n\n" + HELP, kb)


def cmd_balance(db: Session, tg: TelegramAPI, chat_id: int) -> None:
    ws = _wallets(db)
    if not ws:
        _send(tg, chat_id, "Кошельков пока нет. Создайте их в приложении FINTRACK.")
        return
    d = analytics.dashboard(db, "month")
    lines = ["<b>Остатки</b>"]
    for w in ws:
        lines.append(f"• {esc(w.name)}: {money(w.current_balance_minor, w.currency)}")
    lines.append("")
    lines.append(f"Всего: <b>{money(to_minor(d['total_balance']))}</b>")
    if to_minor(d["reserved_for_goals"]):
        lines.append(f"Отложено на цели: {money(to_minor(d['reserved_for_goals']))}")
        lines.append(f"Свободно: <b>{money(to_minor(d['available']))}</b>")
    for cur, v in d["other_currencies"].items():
        lines.append(f"В {cur}: {money(to_minor(v), cur)} (не пересчитывается в тенге)")
    _send(tg, chat_id, "\n".join(lines))


PERIOD_WORDS = {"день": "day", "сегодня": "day", "неделя": "week", "неделю": "week", "месяц": "month",
                "год": "year"}


def cmd_report(db: Session, tg: TelegramAPI, chat_id: int, arg: str) -> None:
    period = PERIOD_WORDS.get(arg.strip().lower(), "month")
    today = today_local()
    sm = analytics.summary(db, period, today)
    cats = analytics.categories(db, period, today)["items"]
    title = {"day": f"Сегодня, {today.day} {MONTHS_GEN[today.month - 1]}",
             "week": f"Неделя с {sm['start'][8:10]}.{sm['start'][5:7]}",
             "month": f"{MONTHS_NOM[today.month - 1]} {today.year}", "year": f"{today.year} год"}[period]
    text = notifications.summary_text(title, sm, cats)
    if sm["avg_daily_expense"] and period != "day":
        text += f"\nВ среднем в день: {money(to_minor(sm['avg_daily_expense']))}"
    prev = sm["previous"]
    if prev["expense_change_pct"] is not None:
        sign = "+" if prev["expense_change_pct"] > 0 else ""
        text += f"\nРасходы к прошлому периоду: {sign}{prev['expense_change_pct']:g}%"
    if period == "month":
        bs = budgets.status(db, today)
        if bs:
            text += "\n\n<b>Бюджеты</b>"
            for b in bs:
                mark = "🔴" if b["pct"] >= 100 else "🟠" if b["pct"] >= 90 else "🟡" if b["pct"] >= 70 else "🟢"
                text += f"\n{mark} {esc(b['name'])}: {money(b['spent_minor'])} из {money(b['limit_minor'])}"
    if sm["transactions_count"] == 0:
        text = f"<b>{title}</b>\nЗа этот период операций нет."
    _send(tg, chat_id, text)


def cmd_goals(db: Session, tg: TelegramAPI, chat_id: int) -> None:
    gs = [g for g in goals.progress(db, today_local()) if g["status"] != "archived"]
    if not gs:
        _send(tg, chat_id, "Целей пока нет. Создайте цель в приложении FINTRACK.")
        return
    lines = ["<b>Цели</b>"]
    for g in gs:
        bar = "▓" * int(g["pct"] // 10) + "░" * (10 - int(g["pct"] // 10))
        lines.append(f"\n🎯 <b>{esc(g['name'])}</b>\n{bar} {g['pct']:g}%\n"
                     f"{money(g['current_minor'], g['currency'])} из {money(g['target_minor'], g['currency'])}")
        if g["status"] == "achieved" or g["left_minor"] == 0:
            lines.append("✅ Цель достигнута")
        elif g["monthly_minor"]:
            td = g["target_date"]
            lines.append(f"Откладывать {money(g['monthly_minor'], g['currency'])} в месяц "
                         f"до {td.day} {MONTHS_GEN[td.month - 1]} {td.year}")
        elif g["overdue"]:
            lines.append("Срок прошёл: обновите дату или сумму в приложении")
    _send(tg, chat_id, "\n".join(lines))


# ---------------------------------------------------------------- ввод операции

def _pending_awaiting_amount(db: Session, chat_id: int) -> BotPendingAction | None:
    p = db.scalars(select(BotPendingAction).where(BotPendingAction.chat_id == chat_id,
                                                  BotPendingAction.status == "pending",
                                                  BotPendingAction.expires_at > now_local())
                   .order_by(BotPendingAction.created_at.desc()).limit(1)).first()
    if p is not None and p.payload.get("await_amount") is not None:
        return p
    return None


def handle_text(db: Session, tg: TelegramAPI, chat_id: int, text: str) -> None:
    ws = _wallets(db)
    wrefs = [WalletRef(w.id, w.name, w.type, tuple(w.aliases or ())) for w in ws]
    crefs = [CategoryRef(c.id, c.code, c.name, c.kind) for c in _categories(db)]

    waiting = _pending_awaiting_amount(db, chat_id)
    if waiting is not None:
        try:
            amount = to_minor(text.strip().replace("тенге", "").replace("тг", "").strip())
        except MoneyError:
            amount = None
        if amount is None:
            got = parse(text, wrefs, crefs, today_local())
            if len(got) == 1 and got[0].amount and not got[0].description:
                amount = to_minor(got[0].amount)
        if amount and amount > 0:
            drafts = _drafts(waiting)
            drafts[waiting.payload["await_amount"]].amount = Decimal(amount) / 100
            _save_drafts(waiting, drafts, await_amount=None)
            waiting.message_id = None  # новый вопрос — новым сообщением, под ответом
            advance(db, tg, waiting)
            return
        waiting.status = "cancelled"  # пришла новая операция вместо суммы
        db.commit()

    drafts = parse(text, wrefs, crefs, today_local())
    if not drafts:
        _send(tg, chat_id, "Не понял операцию. Напишите, например: <i>Купил продукты на 4500 с Kaspi</i>.\n/help")
        return
    if len(drafts) > 10:
        _send(tg, chat_id, "Слишком много записей в одном сообщении. Разбейте на части, не больше 10.")
        return
    p = BotPendingAction(id=uuid.uuid4(), chat_id=chat_id, payload={}, status="pending",
                         expires_at=now_local() + PENDING_TTL)
    _save_drafts(p, drafts, source_text_len=len(text))
    db.add(p)
    db.commit()
    advance(db, tg, p)


def _confirm(db: Session, tg: TelegramAPI, p: BotPendingAction, callback_id: str) -> None:
    drafts = _drafts(p)
    if any(d.missing() for d in drafts):
        tg.call("answerCallbackQuery", callback_query_id=callback_id, text="Не всё заполнено")
        advance(db, tg, p)
        return
    ids: list[int] = []
    try:
        for n, d in enumerate(drafts):
            tx, _ = ledger.create_transaction(
                db, TxInput(kind=d.kind, amount_minor=to_minor(d.amount), wallet_id=d.wallet_id,
                            to_wallet_id=d.to_wallet_id, category_id=d.category_id, occurred_at=_occurred(d),
                            description=d.description),
                source="bot", actor="bot", idempotency_key=f"bot:{p.id.hex}:{n}")
            ids.append(tx.id)
        p.status = "confirmed"
        p.transaction_ids = ids
        db.commit()
    except LedgerError as e:
        db.rollback()
        tg.call("answerCallbackQuery", callback_query_id=callback_id, text=e.detail[:190], show_alert=True)
        return

    tg.call("answerCallbackQuery", callback_query_id=callback_id, text="Сохранено")
    ws = {w.id: w for w in db.scalars(select(Wallet))}
    cats = {c.id: c for c in db.scalars(select(Category))}
    touched = {d.wallet_id for d in drafts} | {d.to_wallet_id for d in drafts if d.to_wallet_id}
    text = "✅ <b>Сохранено</b>\n\n" + "\n\n".join(_describe(d, ws, cats) for d in drafts)
    text += "\n\n" + "\n".join(f"{esc(ws[w].name)}: {money(ws[w].current_balance_minor, ws[w].currency)}"
                               for w in sorted(touched))
    _edit(tg, p.chat_id, p.message_id, text, [[_btn("↩️ Отменить запись", "undo", p)]]) if p.message_id else \
        _send(tg, p.chat_id, text)
    notifications.after_transactions(db, tg, ids)


def _undo(db: Session, tg: TelegramAPI, p: BotPendingAction, callback_id: str) -> None:
    if p.status != "confirmed":
        tg.call("answerCallbackQuery", callback_query_id=callback_id, text="Нечего отменять")
        return
    for tx_id in p.transaction_ids:
        ledger.void_transaction(db, tx_id, actor="bot")
    p.status = "cancelled"
    db.commit()
    tg.call("answerCallbackQuery", callback_query_id=callback_id, text="Запись отменена")
    if p.message_id:
        _edit(tg, p.chat_id, p.message_id, "↩️ Запись отменена. В истории она осталась с пометкой «отменена».")


def handle_callback(db: Session, tg: TelegramAPI, cq: dict[str, Any]) -> None:
    cid = cq["id"]
    try:
        action, pid, arg = cq.get("data", "").split(":", 2)
        pending_id = uuid.UUID(hex=pid)
    except ValueError:
        tg.call("answerCallbackQuery", callback_query_id=cid)
        return
    p = db.scalars(select(BotPendingAction).where(BotPendingAction.id == pending_id).with_for_update()).first()
    chat_id = cq.get("message", {}).get("chat", {}).get("id")
    if p is None or p.chat_id != chat_id:
        tg.call("answerCallbackQuery", callback_query_id=cid, text="Черновик не найден")
        return
    if action == "undo":
        _undo(db, tg, p, cid)
        return
    if p.status == "confirmed":
        tg.call("answerCallbackQuery", callback_query_id=cid, text="Уже сохранено")
        return
    if p.status != "pending" or p.expires_at < now_local():
        tg.call("answerCallbackQuery", callback_query_id=cid, text="Черновик устарел, напишите операцию заново")
        return
    if action == "ok":
        _confirm(db, tg, p, cid)
        return
    if action == "no":
        p.status = "cancelled"
        db.commit()
        tg.call("answerCallbackQuery", callback_query_id=cid, text="Отменено")
        if p.message_id:
            _edit(tg, p.chat_id, p.message_id, "❌ Не сохранено.")
        return

    drafts = _drafts(p)
    tg.call("answerCallbackQuery", callback_query_id=cid)
    if action in ("ew", "ec"):
        i = int(arg)
        if action == "ew":
            drafts[i].wallet_id = None
            if drafts[i].kind == "transfer":
                drafts[i].to_wallet_id = None
        else:
            drafts[i].category_id = None
        _save_drafts(p, drafts)
        advance(db, tg, p)
        return
    try:
        idx, val = arg.split(".", 1)
        i, value = int(idx), int(val)
        d = drafts[i]
    except (ValueError, IndexError):
        return
    if action == "c":
        cat = db.get(Category, value)
        if cat is None or cat.kind != d.kind:
            return
        d.category_id = value
    elif action == "w":
        if db.get(Wallet, value) is None:
            return
        # один выбор кошелька — для всех записей фразы, где он не указан
        for x in drafts:
            if x.wallet_id is None and (x is d or x.kind != "transfer"):
                x.wallet_id = value
        if d.kind == "transfer" and d.to_wallet_id == value:
            d.to_wallet_id = None
    elif action == "tw":
        if db.get(Wallet, value) is None or value == d.wallet_id:
            return
        d.to_wallet_id = value
    else:
        return
    _save_drafts(p, drafts)
    advance(db, tg, p)


# ---------------------------------------------------------------- точка входа

def handle_update(db: Session, tg: TelegramAPI, update: dict[str, Any]) -> None:
    if _seen(update.get("update_id")):
        return
    owner = get_settings().owner_telegram_id

    if "callback_query" in update:
        cq = update["callback_query"]
        if cq.get("from", {}).get("id") != owner:
            tg.call("answerCallbackQuery", callback_query_id=cq.get("id"), text="Нет доступа")
            return
        handle_callback(db, tg, cq)
        return

    msg = update.get("message")
    if not msg:
        return
    chat = msg.get("chat", {})
    if msg.get("from", {}).get("id") != owner:
        if chat.get("type") == "private":
            _send(tg, chat["id"], "Это личный бот. Доступ закрыт.")
        return
    if chat.get("type") != "private":
        return
    chat_id = chat["id"]
    text = (msg.get("text") or "").strip()
    if not text:
        _send(tg, chat_id, "Я понимаю только текст. Напишите операцию фразой, например: <i>такси 1500</i>.")
        return
    if len(text) > 1000:
        _send(tg, chat_id, "Слишком длинное сообщение.")
        return
    if text.startswith("/"):
        cmd, _, arg = text.partition(" ")
        cmd = cmd[1:].split("@")[0].lower()
        if cmd == "start":
            cmd_start(db, tg, chat_id)
        elif cmd == "help":
            _send(tg, chat_id, HELP)
        elif cmd == "balance":
            cmd_balance(db, tg, chat_id)
        elif cmd == "report":
            cmd_report(db, tg, chat_id, arg)
        elif cmd == "goals":
            cmd_goals(db, tg, chat_id)
        elif cmd == "add":
            if arg.strip():
                handle_text(db, tg, chat_id, arg)
            else:
                _send(tg, chat_id, "Напишите операцию одной фразой, например:\n<i>Купил продукты на 4500 с Kaspi</i>")
        else:
            _send(tg, chat_id, "Не знаю такой команды. /help")
        return
    handle_text(db, tg, chat_id, text)
