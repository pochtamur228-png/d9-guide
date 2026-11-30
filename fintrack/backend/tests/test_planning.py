from datetime import date, timedelta

from app.services import coach
from app.timeutil import today_local
from tests.test_analytics import API


def this_month():
    return today_local().strftime("%Y-%m")


def month_offset(n):
    d = today_local().replace(day=1)
    for _ in range(n):
        d = (d - timedelta(days=1)).replace(day=1)
    return d


# ---------------------------------------------------------------- бюджеты

def test_budget_crud_and_status(client, mk, cat):
    w = mk.wallet("Kaspi", opening="500000")
    m = this_month()
    r = client.put(f"{API}/budgets", json={"month": m, "category_id": cat["food"], "limit": "60000"})
    assert r.status_code == 200
    mk.tx(kind="expense", amount="45000", wallet_id=w["id"], category_id=cat["food"])
    mk.tx(kind="expense", amount="5000", wallet_id=w["id"], category_id=cat["transport"])
    b = client.get(f"{API}/budgets?month={m}").json()
    item = b["items"][0]
    assert (item["spent"], item["left"], item["pct"], item["level"]) == ("45000.00", "15000.00", 75.0, "warn")
    assert b["unbudgeted_spent"] == "5000.00"
    # обновление того же бюджета, а не дубль
    client.put(f"{API}/budgets", json={"month": m, "category_id": cat["food"], "limit": "40000"})
    b = client.get(f"{API}/budgets?month={m}").json()
    assert len(b["items"]) == 1 and b["items"][0]["level"] == "over"
    # общий бюджет месяца
    client.put(f"{API}/budgets", json={"month": m, "category_id": None, "limit": "100000"})
    b = client.get(f"{API}/budgets?month={m}").json()
    assert b["items"][0]["name"] == "Весь месяц" and b["items"][0]["spent"] == "50000.00"
    assert client.delete(f"{API}/budgets/{b['items'][0]['id']}").status_code == 200
    assert len(client.get(f"{API}/budgets?month={m}").json()["items"]) == 1


def test_budget_validation(client, cat):
    m = this_month()
    assert client.put(f"{API}/budgets", json={"month": m, "category_id": cat["salary"], "limit": "1"}).status_code == 422
    assert client.put(f"{API}/budgets", json={"month": m, "category_id": None, "limit": "0"}).status_code == 422
    assert client.put(f"{API}/budgets", json={"month": "2026-13", "limit": "1"}).status_code == 422


def test_budget_copy(client, cat):
    a, b = "2026-10", "2026-11"
    client.put(f"{API}/budgets", json={"month": a, "category_id": cat["food"], "limit": "60000"})
    client.put(f"{API}/budgets", json={"month": a, "category_id": cat["transport"], "limit": "20000"})
    client.put(f"{API}/budgets", json={"month": b, "category_id": cat["food"], "limit": "70000"})
    r = client.post(f"{API}/budgets/copy", json={"from_month": a, "to_month": b}).json()
    assert r["copied"] == 1
    limits = {i["name"]: i["limit"] for i in r["items"]}
    assert limits == {"Продукты": "70000.00", "Транспорт": "20000.00"}  # существующий не перезаписан


def test_budget_suggestions_from_history_only(client, mk, cat):
    assert client.get(f"{API}/budgets/suggestions").json()["items"] == []
    w = mk.wallet("Kaspi", opening="900000")
    for n, amt in ((1, "52000"), (2, "61000")):
        d = month_offset(n).replace(day=10)
        mk.tx(kind="expense", amount=amt, wallet_id=w["id"], category_id=cat["food"], occurred_at=f"{d}T12:00:00+05:00")
    s = client.get(f"{API}/budgets/suggestions").json()["items"]
    assert len(s) == 1
    assert (s[0]["months"], s[0]["average"], s[0]["suggested"], s[0]["max"]) == (2, "56500.00", "57000.00", "61000.00")


# ---------------------------------------------------------------- цели

def test_goal_reserves_do_not_double_count(client, mk):
    sav = mk.wallet("Депозит", type="savings", opening="300000")
    card = mk.wallet("Kaspi", opening="100000")
    g1 = client.post(f"{API}/goals", json={"name": "Ноутбук", "target": "400000"}).json()
    g2 = client.post(f"{API}/goals", json={"name": "Отпуск", "target": "200000"}).json()
    r = client.post(f"{API}/goals/{g1['id']}/contributions", json={"wallet_id": sav["id"], "amount": "250000"})
    assert r.status_code == 200 and r.json()["current"] == "250000.00" and r.json()["pct"] == 62.5
    # на депозите свободно только 50 000 — больше на вторую цель не отложить
    r = client.post(f"{API}/goals/{g2['id']}/contributions", json={"wallet_id": sav["id"], "amount": "60000"})
    assert r.status_code == 422 and r.json()["error"] == "not_enough_free"
    assert client.post(f"{API}/goals/{g2['id']}/contributions",
                       json={"wallet_id": sav["id"], "amount": "50000"}).status_code == 200
    d = client.get(f"{API}/dashboard").json()
    assert (d["total_balance"], d["reserved_for_goals"], d["available"]) == ("400000.00", "300000.00", "100000.00")
    # отложенное — не расход
    s = client.get(f"{API}/analytics/summary?period=month").json()
    assert s["expense"] == "0.00"
    assert len(d["goals"]) == 2
    _ = card


def test_goal_withdraw_and_achieved(client, mk):
    sav = mk.wallet("Депозит", type="savings", opening="100000")
    g = client.post(f"{API}/goals", json={"name": "Телефон", "target": "100000"}).json()
    r = client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": sav["id"], "amount": "100000"}).json()
    assert r["status"] == "achieved" and r["pct"] == 100.0
    bad = client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": sav["id"], "amount": "-150000"})
    assert bad.status_code == 422 and bad.json()["error"] == "not_enough_reserved"
    r = client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": sav["id"], "amount": "-30000"}).json()
    assert r["status"] == "active" and r["current"] == "70000.00"
    hist = client.get(f"{API}/goals/{g['id']}/contributions").json()
    assert [h["amount"] for h in hist] == ["-30000.00", "100000.00"]


def test_goal_currency_and_archived_wallet(client, mk):
    usd = mk.wallet("USD", type="savings", currency="USD", opening="1000")
    g = client.post(f"{API}/goals", json={"name": "Цель", "target": "1000"}).json()
    r = client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": usd["id"], "amount": "10"})
    assert r.status_code == 422 and r.json()["error"] == "currency_mismatch"


def test_goal_monthly_recommendation(client, mk):
    target_date = (today_local().replace(day=1) + timedelta(days=95)).replace(day=1)
    g = client.post(f"{API}/goals", json={"name": "Машина", "target": "900000",
                                           "target_date": target_date.isoformat()}).json()
    assert g["monthly"] is not None
    from decimal import Decimal
    assert Decimal(g["monthly"]) * 4 >= Decimal("900000") >= Decimal(g["monthly"]) * 2
    assert client.post(f"{API}/goals", json={"name": "Прошлое", "target": "1",
                                              "target_date": "2020-01-01"}).status_code == 422


def test_goal_archive_releases_reserve_and_wallet_archive_rule(client, mk):
    sav = mk.wallet("Депозит", type="savings", opening="50000")
    g = client.post(f"{API}/goals", json={"name": "Цель", "target": "100000"}).json()
    client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": sav["id"], "amount": "50000"})
    assert client.get(f"{API}/dashboard").json()["available"] == "0.00"
    r = client.post(f"{API}/goals/{g['id']}/archive").json()
    assert r["items"] == []
    assert client.get(f"{API}/dashboard").json()["available"] == "50000.00"
    all_goals = client.get(f"{API}/goals?include_archived=true").json()["items"]
    assert all_goals[0]["status"] == "archived" and all_goals[0]["current"] == "0.00"


def test_overspent_reserve_is_flagged(client, mk, cat):
    sav = mk.wallet("Депозит", type="savings", opening="50000")
    g = client.post(f"{API}/goals", json={"name": "Цель", "target": "100000"}).json()
    client.post(f"{API}/goals/{g['id']}/contributions", json={"wallet_id": sav["id"], "amount": "50000"})
    mk.tx(kind="expense", amount="20000", wallet_id=sav["id"], category_id=cat["healthcare"])
    goals = client.get(f"{API}/goals").json()
    assert goals["overcommitted"][0]["reserved"] == "50000.00"
    d = client.get(f"{API}/dashboard").json()
    assert d["reserved_for_goals"] == "30000.00" and d["available"] == "0.00"  # не уходим в выдуманный минус


# ---------------------------------------------------------------- коуч

def test_coach_without_data(client):
    r = client.get(f"{API}/coach/insights").json()
    assert r["enough_data"] is False and r["insights"] == [] and "нет записей" in r["message"]


def test_coach_short_history_only_facts(client, mk, cat):
    w = mk.wallet("Kaspi", opening="100000")
    m = this_month()
    client.put(f"{API}/budgets", json={"month": m, "category_id": cat["food"], "limit": "10000"})
    mk.tx(kind="expense", amount="12000", wallet_id=w["id"], category_id=cat["food"])
    r = client.get(f"{API}/coach/insights").json()
    assert r["enough_data"] is False
    assert [i["id"] for i in r["insights"]] == ["budget_exceeded"]
    assert r["insights"][0]["evidence"]["spent"] == 1_200_000


def test_coach_trends(client, mk, cat, db):
    today = date(2026, 11, 20)
    s = db
    # история за август–октябрь + текущий месяц с ростом расходов на продукты
    w = mk.wallet("Kaspi", opening="2000000")
    for mm in (8, 9, 10):
        mk.tx(kind="income", amount="300000", wallet_id=w["id"], category_id=cat["salary"],
              occurred_at=f"2026-{mm:02d}-05T10:00:00+05:00")
        mk.tx(kind="expense", amount="100000", wallet_id=w["id"], category_id=cat["food"],
              occurred_at=f"2026-{mm:02d}-12T10:00:00+05:00")
        mk.tx(kind="expense", amount="5000", wallet_id=w["id"], category_id=cat["subscriptions"],
              occurred_at=f"2026-{mm:02d}-15T10:00:00+05:00")
    mk.tx(kind="expense", amount="120000", wallet_id=w["id"], category_id=cat["food"],
          occurred_at="2026-11-10T10:00:00+05:00")
    r = coach.insights(s, today)
    ids = [i["id"] for i in r["insights"]]
    assert r["enough_data"] is True
    assert "pace_up" in ids and "forecast" in ids and "category_growth" in ids and "subscriptions" in ids
    assert "savings_good" in ids
    pace = next(i for i in r["insights"] if i["id"] == "pace_up")
    assert pace["evidence"]["projected"] == 12_000_000 * 30 // 20
    growth = next(i for i in r["insights"] if i["id"] == "category_growth")
    assert growth["evidence"]["category_id"] == cat["food"] and growth["evidence"]["months"] == 2  # август неполный


# ---------------------------------------------------------------- индекс

def test_score_no_data(client):
    r = client.get(f"{API}/score").json()
    assert r["score"] is None
    assert all(f["value"] is None for f in r["factors"])
    assert "не кредитный рейтинг" in r["disclaimer"]


def test_score_factors(client, mk, cat, db):
    s = db
    w = mk.wallet("Kaspi", opening="0")
    mk.wallet("Депозит", type="savings", opening="300000")
    for mm, exp in ((8, "100000"), (9, "100000"), (10, "100000")):
        mk.tx(kind="income", amount="300000", wallet_id=w["id"], category_id=cat["salary"],
              occurred_at=f"2026-{mm:02d}-05T10:00:00+05:00")
        mk.tx(kind="expense", amount=exp, wallet_id=w["id"], category_id=cat["food"],
              occurred_at=f"2026-{mm:02d}-12T10:00:00+05:00")
    client.put(f"{API}/budgets", json={"month": "2026-10", "category_id": cat["food"], "limit": "90000"})
    client.put(f"{API}/budgets", json={"month": "2026-09", "category_id": cat["food"], "limit": "150000"})
    r = coach.score(s, date(2026, 11, 20))
    f = {x["id"]: x for x in r["factors"]}
    assert f["budget"]["value"] == 0.5          # 1 из 2 бюджетов соблюдён
    assert f["savings"]["value"] == 1.0         # все 3 месяца в плюс
    assert f["stability"]["value"] == 1.0       # расходы одинаковые
    assert f["emergency"]["value"] == 1.0       # 300 000 / 100 000 = 3 месяца
    assert f["tracking"]["value"] is not None
    assert sum(x["weight"] for x in r["factors"] if x["value"] is not None) == 100
    assert 0 <= r["score"] <= 100


def test_dashboard_has_planning_blocks(client, mk, cat):
    mk.wallet("Kaspi", opening="1000")
    d = client.get(f"{API}/dashboard").json()
    assert {"budgets", "goals", "score"} <= set(d)
