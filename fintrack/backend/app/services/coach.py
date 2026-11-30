"""Финансовый коуч и индекс дисциплины. Только детерминированные расчёты по реальным записям.

Каждый вывод содержит цифры, из которых он получен (evidence). Если данных мало, вывода нет:
вместо догадок возвращается «недостаточно данных» и что для этого нужно.
"""
import calendar
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Category, Transaction, TransactionEntry, Wallet
from app.services import analytics, budgets
from app.services.fmt import money
from app.timeutil import Range, month_start, next_month, today_local, tz

MIN_DAYS_FOR_TRENDS = 14


def _first_tx_date(db: Session) -> date | None:
    first = db.scalar(select(func.min(Transaction.occurred_at)).where(Transaction.status == "posted"))
    return first.astimezone(tz()).date() if first else None


def _month_totals(db: Session, m: date) -> dict[str, int]:
    return analytics.totals(db, Range(m, next_month(m)))


def _prev_months(m: date, n: int) -> list[date]:
    out, cur = [], m
    for _ in range(n):
        cur = month_start(cur - timedelta(days=1))
        out.append(cur)
    return out


def _ins(id_: str, level: str, title: str, text: str, **evidence: Any) -> dict[str, Any]:
    return {"id": id_, "level": level, "title": title, "text": text, "evidence": evidence}


def insights(db: Session, today: date | None = None) -> dict[str, Any]:
    today = today or today_local()
    m = month_start(today)
    first = _first_tx_date(db)
    if first is None:
        return {"enough_data": False, "data_days": 0, "insights": [],
                "message": "Пока нет записей. Добавьте доходы и расходы — советы появятся через пару недель учёта."}
    data_days = (today - first).days + 1
    dim = calendar.monthrange(today.year, today.month)[1]
    elapsed = today.day
    cur = _month_totals(db, m)
    out: list[dict[str, Any]] = []

    # --- факты текущего месяца (не требуют истории)
    for b in budgets.status(db, today):
        if b["pct"] >= 100:
            out.append(_ins("budget_exceeded", "warning", f"Бюджет «{b['name']}» превышен",
                            f"Потрачено {money(b['spent_minor'])} при лимите {money(b['limit_minor'])}.",
                            spent=b["spent_minor"], limit=b["limit_minor"], budget_id=b["budget_id"]))
        elif elapsed >= 5 and b["spent_minor"] * dim // elapsed > b["limit_minor"]:
            proj = b["spent_minor"] * dim // elapsed
            out.append(_ins("budget_pace", "warning", f"«{b['name']}»: лимит может закончиться",
                            f"При текущем темпе к концу месяца выйдет около {money(proj)} "
                            f"при лимите {money(b['limit_minor'])}. Чтобы уложиться, в день можно "
                            f"тратить не больше {money(max(0, b['limit_minor'] - b['spent_minor']) // max(1, dim - elapsed + 1))}.",
                            spent=b["spent_minor"], limit=b["limit_minor"], projected=proj, days_elapsed=elapsed,
                            days_in_month=dim))
    if cur["income"] > 0 and cur["expense"] > cur["income"]:
        out.append(_ins("expense_over_income", "warning", "Расходы больше доходов",
                        f"В этом месяце потрачено {money(cur['expense'])}, а получено {money(cur['income'])}.",
                        income=cur["income"], expense=cur["expense"]))

    small = db.execute(
        select(func.count(), func.coalesce(func.sum(-TransactionEntry.amount_minor), 0))
        .select_from(TransactionEntry).join(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .where(Transaction.status == "posted", Transaction.kind == "expense",
               TransactionEntry.currency == get_settings().base_currency,
               TransactionEntry.amount_minor > -200_000,
               Transaction.occurred_at >= Range(m, next_month(m)).start_dt,
               Transaction.occurred_at < Range(m, next_month(m)).end_dt)
    ).one()
    if small[0] >= 15:
        out.append(_ins("small_purchases", "info", "Много мелких трат",
                        f"{small[0]} покупок дешевле 2 000 ₸ в этом месяце — вместе {money(int(small[1]))}. "
                        "По отдельности незаметно, в сумме ощутимо.", count=int(small[0]), total=int(small[1])))

    if data_days < MIN_DAYS_FOR_TRENDS:
        return {"enough_data": False, "data_days": data_days, "insights": out,
                "message": f"Учёт ведётся {data_days} дн. Тренды и прогнозы появятся после "
                           f"{MIN_DAYS_FOR_TRENDS} дней записей."}

    prev = _prev_months(m, 3)
    prev_tot = {pm: _month_totals(db, pm) for pm in prev}
    full_prev = [pm for pm in prev if first <= pm]  # месяц учтён целиком

    # --- темп расходов против прошлого месяца
    if full_prev and full_prev[0] == prev[0] and elapsed >= 7 and prev_tot[prev[0]]["expense"] > 0:
        proj = cur["expense"] * dim // elapsed
        last = prev_tot[prev[0]]["expense"]
        diff = (proj - last) * 100 // last
        if diff >= 10:
            out.append(_ins("pace_up", "warning", "Тратите быстрее, чем в прошлом месяце",
                            f"Прогноз расходов на месяц — {money(proj)}, это на {diff}% больше, чем в прошлом "
                            f"({money(last)}).", projected=proj, last_month=last, change_pct=diff))
        elif diff <= -10:
            out.append(_ins("pace_down", "good", "Тратите меньше, чем в прошлом месяце",
                            f"Прогноз расходов — {money(proj)}, на {-diff}% меньше прошлого месяца ({money(last)}).",
                            projected=proj, last_month=last, change_pct=diff))
        out.append(_ins("forecast", "info", "Прогноз на конец месяца",
                        f"Если темп сохранится, расходы за месяц составят около {money(proj)}. "
                        f"Уже получено доходов: {money(cur['income'])}.",
                        projected_expense=proj, income_so_far=cur["income"], days_elapsed=elapsed,
                        days_in_month=dim))

    # --- рост по категориям против среднего
    if len(full_prev) >= 2 and elapsed >= 7:
        now_by = budgets.spent_by_category(db, m)
        hist: dict[int, list[int]] = {}
        for pm in full_prev:
            for cid, s in budgets.spent_by_category(db, pm).items():
                hist.setdefault(cid, []).append(s)
        growth = []
        for cid, vals in hist.items():
            avg = sum(vals) // len(full_prev)
            proj = now_by.get(cid, 0) * dim // elapsed
            if avg >= 500_000 and proj >= avg * 13 // 10:
                growth.append((proj * 100 // avg - 100, cid, avg, proj))
        cats = {c.id: c for c in db.scalars(select(Category))}
        for pct, cid, avg, proj in sorted(growth, reverse=True)[:2]:
            out.append(_ins("category_growth", "warning", f"«{cats[cid].name}» растёт",
                            f"Прогноз на месяц {money(proj)} против обычных {money(avg)} (+{pct}%).",
                            category_id=cid, average=avg, projected=proj, change_pct=pct,
                            months=len(full_prev)))

    # --- подписки и норма сбережений прошлого месяца
    if full_prev and full_prev[0] == prev[0]:
        sub_id = db.scalar(select(Category.id).where(Category.code == "subscriptions"))
        subs = budgets.spent_by_category(db, prev[0]).get(sub_id, 0) if sub_id else 0
        if subs > 0:
            out.append(_ins("subscriptions", "info", "Подписки",
                            f"В прошлом месяце подписки стоили {money(subs)}. Проверьте, всеми ли вы пользуетесь.",
                            monthly=subs))
        pt = prev_tot[prev[0]]
        if pt["income"] > 0:
            rate = (pt["income"] - pt["expense"]) * 100 // pt["income"]
            if rate >= 20:
                out.append(_ins("savings_good", "good", "Хорошая норма сбережений",
                                f"В прошлом месяце сохранено {rate}% дохода.", rate_pct=rate))
            elif rate < 0:
                out.append(_ins("savings_negative", "warning", "Прошлый месяц — в минус",
                                f"Расходы превысили доходы на {money(pt['expense'] - pt['income'])}.",
                                rate_pct=rate))

    return {"enough_data": True, "data_days": data_days, "insights": out, "message": None}


# ---------------------------------------------------------------- индекс дисциплины

FACTORS = [
    ("budget", "Соблюдение бюджетов", 30),
    ("savings", "Регулярность сбережений", 25),
    ("tracking", "Регулярность учёта", 20),
    ("stability", "Стабильность расходов", 15),
    ("emergency", "Финансовая подушка", 10),
]


def score(db: Session, today: date | None = None) -> dict[str, Any]:
    """Прозрачный индекс 0–100. Факторы без данных не учитываются, веса остальных пересчитываются.
    Не зависит от размера дохода: смотрим на долю и регулярность, а не на суммы."""
    today = today or today_local()
    m = month_start(today)
    first = _first_tx_date(db)
    prev = [pm for pm in _prev_months(m, 3) if first and first <= pm]
    values: dict[str, tuple[float | None, str]] = {}

    # 1. бюджеты прошлых полных месяцев: доля не превышенных
    checked = kept = 0
    for pm in prev:
        for b in budgets.status(db, pm):
            checked += 1
            kept += b["spent_minor"] <= b["limit_minor"]
    values["budget"] = (kept / checked, f"Не превышено {kept} из {checked} бюджетов за прошлые месяцы") \
        if checked else (None, "Нет бюджетов за прошлые полные месяцы")

    # 2. сбережения: в скольких полных месяцах доход > расходов
    tots = [analytics.totals(db, Range(pm, next_month(pm))) for pm in prev]
    with_income = [t for t in tots if t["income"] > 0]
    if with_income:
        good = sum(1 for t in with_income if t["income"] > t["expense"])
        values["savings"] = (good / len(with_income),
                             f"Месяцев с остатком после расходов: {good} из {len(with_income)}")
    else:
        values["savings"] = (None, "Нет полных месяцев с доходами")

    # 3. учёт: дни с записями за последние 30 дней (20+ дней — максимум)
    since = today - timedelta(days=29)
    if first and first <= since:
        days = db.scalar(select(func.count(func.distinct(cast(func.timezone(get_settings().timezone,
                                                                            Transaction.occurred_at), Date))))
                         .where(Transaction.status == "posted", Transaction.source.in_(("manual", "bot")),
                                Transaction.occurred_at >= Range(since, today + timedelta(days=1)).start_dt))
        values["tracking"] = (min(1.0, (days or 0) / 20), f"Записи были в {days or 0} из последних 30 дней")
    else:
        values["tracking"] = (None, "Учёт ведётся меньше 30 дней")

    # 4. стабильность: разброс месячных расходов (коэффициент вариации)
    exps = [t["expense"] for t in tots if t["expense"] > 0]
    if len(exps) >= 2:
        mean = sum(exps) / len(exps)
        sd = (sum((x - mean) ** 2 for x in exps) / len(exps)) ** 0.5
        cv = sd / mean
        values["stability"] = (max(0.0, 1 - cv / 0.5), f"Расходы по месяцам отличаются в среднем на {round(cv * 100)}%")
    else:
        values["stability"] = (None, "Нужно минимум 2 полных месяца")

    # 5. подушка: сбережения / средний месячный расход (3 месяца — максимум)
    savings_bal = int(db.scalar(select(func.coalesce(func.sum(Wallet.current_balance_minor), 0))
                                .where(Wallet.is_active, Wallet.type == "savings",
                                       Wallet.currency == get_settings().base_currency)) or 0)
    if exps:
        avg = sum(exps) // len(exps)
        months_cov = savings_bal / avg if avg else 0
        values["emergency"] = (min(1.0, max(0.0, months_cov / 3)),
                               f"Сбережений хватит на {months_cov:.1f} мес. обычных расходов (цель — 3)")
    else:
        values["emergency"] = (None, "Нет данных о месячных расходах")

    total_w = sum(w for k, _, w in FACTORS if values[k][0] is not None)
    factors = []
    score_val = 0.0
    for key, name, w in FACTORS:
        v, why = values[key]
        eff_w = (w / total_w * 100) if (v is not None and total_w) else 0
        pts = v * eff_w if v is not None else 0
        score_val += pts
        factors.append({"id": key, "name": name, "base_weight": w, "weight": round(eff_w, 1),
                        "value": None if v is None else round(v, 3), "points": round(pts, 1), "explanation": why})
    return {
        "score": round(score_val) if total_w else None,
        "factors": factors,
        "method": "Каждый фактор оценивается от 0 до 1 и умножается на вес. Факторы без данных не учитываются, "
                  "их вес делится между остальными.",
        "disclaimer": "Это личный ориентир для привычек, а не кредитный рейтинг и не научная оценка. "
                      "Размер дохода на индекс не влияет.",
    }

