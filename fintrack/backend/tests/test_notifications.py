from datetime import date, datetime, time

import pytest
from sqlalchemy import select

from app.db import get_session
from app.models import Budget, FinancialGoal, GoalContribution, Notification, OwnerSettings
from app.services import notifications
from app.timeutil import tz
from tests.test_analytics import API


@pytest.fixture
def db():
    gen = get_session()
    s = next(gen)
    yield s
    gen.close()


def notes(tg):
    return [p["text"] for p in tg.sent("sendMessage")]


def test_large_expense_alert_once(client, mk, cat, tg, db):
    w = mk.wallet("Kaspi", opening="1000000")
    mk.tx(kind="expense", amount="49999", wallet_id=w["id"], category_id=cat["shopping"])
    assert notes(tg) == []
    t = mk.tx(kind="expense", amount="50000", wallet_id=w["id"], category_id=cat["shopping"], description="Телефон")
    assert len(notes(tg)) == 1 and "Крупная трата" in notes(tg)[0] and "Телефон" in notes(tg)[0]
    notifications.after_transactions(db, tg, [t["id"]])
    assert len(notes(tg)) == 1  # без дублей
    assert db.scalar(select(Notification.status)) == "sent"


def test_large_expense_respects_settings(client, mk, cat, tg):
    client.patch(f"{API}/settings", json={"notify_large_expense": False})
    w = mk.wallet("Kaspi", opening="1000000")
    mk.tx(kind="expense", amount="90000", wallet_id=w["id"], category_id=cat["shopping"])
    assert notes(tg) == []


def test_budget_thresholds(client, mk, cat, tg, db):
    today = datetime.now(tz()).date()
    db.add(Budget(month=today.replace(day=1), category_id=cat["food"], limit_minor=6_000_000))  # 60 000 ₸
    db.commit()
    w = mk.wallet("Kaspi", opening="1000000")
    mk.tx(kind="expense", amount="40000", wallet_id=w["id"], category_id=cat["food"])  # 66.7%
    assert notes(tg) == []
    mk.tx(kind="expense", amount="3000", wallet_id=w["id"], category_id=cat["food"])  # 71.7%
    assert "70%" in notes(tg)[-1] and "Продукты" in notes(tg)[-1]
    mk.tx(kind="expense", amount="11000", wallet_id=w["id"], category_id=cat["food"])  # 90%
    assert "90%" in notes(tg)[-1]
    mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])  # 90.2% — уже было
    assert len(notes(tg)) == 2
    mk.tx(kind="expense", amount="10000", wallet_id=w["id"], category_id=cat["food"])
    assert "исчерпан" in notes(tg)[-1] and "Перерасход" in notes(tg)[-1]
    assert len(notes(tg)) == 3


def test_budget_jump_sends_only_highest(client, mk, cat, tg, db):
    today = datetime.now(tz()).date()
    db.add(Budget(month=today.replace(day=1), category_id=None, limit_minor=1_000_000))
    db.commit()
    w = mk.wallet("Kaspi", opening="1000000")
    mk.tx(kind="expense", amount="15000", wallet_id=w["id"], category_id=cat["transport"])
    assert len(notes(tg)) == 1 and "исчерпан" in notes(tg)[0] and "Весь месяц" in notes(tg)[0]
    statuses = sorted(db.scalars(select(Notification.status)).all())
    assert statuses == ["sent", "skipped", "skipped"]


def test_transfer_does_not_trigger_budget(client, mk, cat, tg, db):
    today = datetime.now(tz()).date()
    db.add(Budget(month=today.replace(day=1), category_id=None, limit_minor=100))
    db.commit()
    a, b = mk.wallet("A", opening="1000"), mk.wallet("B")
    mk.tx(kind="transfer", amount="900", wallet_id=a["id"], to_wallet_id=b["id"])
    assert notes(tg) == []


def at(y, m, d, hh=12, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=tz())


def test_daily_summary_time_and_dedupe(client, mk, cat, tg, db):
    client.patch(f"{API}/settings", json={"notify_daily": True, "daily_summary_time": "21:00:00"})
    w = mk.wallet("Kaspi", opening="10000")
    mk.tx(kind="expense", amount="2000", wallet_id=w["id"], category_id=cat["food"],
          occurred_at="2026-11-20T10:00:00+05:00")
    assert notifications.run_scheduled(db, tg, at(2026, 11, 20, 20, 59)) == []
    assert notifications.run_scheduled(db, tg, at(2026, 11, 20, 21, 0)) == ["daily"]
    assert notifications.run_scheduled(db, tg, at(2026, 11, 20, 21, 1)) == []
    assert "Итоги дня, 20 ноября" in notes(tg)[0] and "2 000 ₸" in notes(tg)[0]
    notifications.run_scheduled(db, tg, at(2026, 11, 21, 22, 0))
    assert "операций не записано" in notes(tg)[-1]


def test_weekly_and_monthly(client, mk, cat, tg, db):
    w = mk.wallet("Kaspi", opening="10000")
    mk.tx(kind="income", amount="300000", wallet_id=w["id"], category_id=cat["salary"],
          occurred_at="2026-10-27T10:00:00+05:00")
    # понедельник 2 ноября и 1 ноября (воскресенье)
    assert notifications.run_scheduled(db, tg, at(2026, 11, 2, 8)) == []  # до 9:00
    assert notifications.run_scheduled(db, tg, at(2026, 11, 2, 10)) == ["weekly"]
    assert "Неделя 26.10–01.11" in notes(tg)[-1]
    assert notifications.run_scheduled(db, tg, at(2026, 11, 1, 10)) == ["monthly"]
    assert "Октябрь 2026" in notes(tg)[-1] and "300 000" in notes(tg)[-1]
    assert notifications.run_scheduled(db, tg, at(2026, 11, 1, 11)) == []
    # пустая неделя — не шлём
    assert notifications.run_scheduled(db, tg, at(2026, 11, 16, 10)) == []


def test_monthly_respects_setting(client, mk, cat, tg, db):
    client.patch(f"{API}/settings", json={"notify_monthly": False})
    w = mk.wallet("Kaspi")
    mk.tx(kind="income", amount="1000", wallet_id=w["id"], category_id=cat["salary"],
          occurred_at="2026-10-27T10:00:00+05:00")
    assert notifications.run_scheduled(db, tg, at(2026, 11, 1, 10)) == []


def test_goal_reminder(client, mk, tg, db):
    w = mk.wallet("Депозит", type="savings", opening="100000")
    g = FinancialGoal(name="Ноутбук", target_minor=40_000_000, target_date=date(2027, 3, 1))
    db.add(g)
    db.flush()
    db.add(GoalContribution(goal_id=g.id, wallet_id=w["id"], amount_minor=10_000_000))
    db.commit()
    assert notifications.run_scheduled(db, tg, at(2026, 12, 1, 10)) == ["goals"]
    assert "Ноутбук" in notes(tg)[-1] and "75 000 ₸" in notes(tg)[-1]  # 300 000 / 4 месяца


def test_failed_delivery_marked(client, mk, cat, db):
    class Down:
        def call(self, *a, **k):
            return None

    w = mk.wallet("Kaspi", opening="1000000")
    t = mk.tx(kind="expense", amount="90000", wallet_id=w["id"], category_id=cat["shopping"])
    db.query(Notification).delete()
    db.commit()
    notifications.after_transactions(db, Down(), [t["id"]])
    assert db.scalar(select(Notification.status)) == "failed"


def test_cron_endpoint(anon, tg, db):
    s = db.get(OwnerSettings, 1)
    s.notify_daily = True
    s.daily_summary_time = time(0, 0)
    db.commit()
    assert anon.post("/internal/cron/wrong").status_code == 404
    r = anon.post("/internal/cron/" + "c" * 40)
    assert r.status_code == 200 and r.json()["sent"] == ["daily"]
