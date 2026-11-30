"""Перенос из Кошелька (money/). Формат записей — как в money/index.html."""
import json
from datetime import datetime

from tests.test_analytics import API

T0 = int(datetime(2026, 9, 1, 12, 0).timestamp() * 1000)
DAY = 86_400_000


def backup(extra=None):
    e = [
        {"id": "a1", "t": T0, "k": "fix", "a": 20000, "d": 20000, "init": 1},
        {"id": "a2", "t": T0 + DAY, "k": "in", "a": 150000, "c": "salary", "n": "Аванс"},
        {"id": "a3", "t": T0 + 2 * DAY, "k": "out", "a": 1000, "c": "transport", "n": "Такси"},
        {"id": "a4", "t": T0 + 3 * DAY, "k": "out", "a": 2500, "c": "cafe", "n": "Обед"},
        {"id": "a5", "t": T0 + 4 * DAY, "k": "save", "a": 15000, "n": "10% с «Аванс»"},
        {"id": "a6", "t": T0 + 5 * DAY, "k": "out", "a": 5000, "c": "transport", "n": "Бензин", "w": 1},
        {"id": "a7", "t": T0 + 6 * DAY, "k": "back", "a": 5000, "n": "Вернули за бензин"},
        {"id": "a8", "t": T0 + 7 * DAY, "k": "take", "a": 3000},
        {"id": "a9", "t": T0 + 8 * DAY, "k": "fix", "a": 160000, "d": -500},
        {"id": "a10", "t": T0 + 9 * DAY, "k": "out", "a": 700, "c": "smoke"},
        {"id": "a11", "t": T0 + 10 * DAY, "k": "in", "a": 3000, "c": "borrow", "n": "У брата"},
        {"id": "bad", "t": "x", "k": "out"},
    ] + (extra or [])
    return json.dumps({"v": 1, "u": T0, "e": e, "s": {"budget": 120000, "pct": 10, "goal": 100000,
                                                     "goalName": "Ноутбук"}}, ensure_ascii=False)


def koshelek_totals(raw):
    """Та же формула, что wallet() и piggy() в money/index.html."""
    s = p = 0
    for e in json.loads(raw)["e"]:
        if not isinstance(e.get("t"), int):
            continue  # битая запись — импорт её тоже пропускает
        k = e.get("k")
        if k in ("in", "take", "back"):
            s += e["a"]
        elif k in ("out", "save"):
            s -= e["a"]
        elif k == "fix":
            s += e.get("d", 0)
        if k == "save":
            p += e["a"]
        elif k == "take":
            p -= e["a"]
    return s, p


def test_preview_does_not_write(client):
    r = client.post(f"{API}/imports/koshelek", json={"backup": backup()}).json()
    assert r["confirmed"] is False
    pv = r["preview"]
    assert pv["to_import"] == 10
    assert pv["by_kind"] == {"income": 3, "expense": 4, "to_piggy": 1, "from_piggy": 1, "adjustments": 1}
    assert pv["opening_balance"] == "20000.00"
    assert pv["goal"]["name"] == "Ноутбук"
    assert len(pv["errors"]) == 1
    assert client.get(f"{API}/wallets").json() == []


def test_import_matches_koshelek_balances(client):
    raw = backup()
    r = client.post(f"{API}/imports/koshelek", json={"backup": raw, "confirm": True}).json()
    assert r["confirmed"] and r["result"]["created"] == 10
    cash_expected, piggy_expected = koshelek_totals(raw)
    ws = {w["name"]: w for w in client.get(f"{API}/wallets").json()}
    assert ws["Наличные"]["current_balance"] == f"{cash_expected}.00"
    assert ws["Копилка (наличные)"]["current_balance"] == f"{piggy_expected}.00"
    assert ws["Наличные"]["opening_balance"] == "20000.00"

    s = client.get(f"{API}/analytics/summary?period=month&date=2026-09-01").json()
    assert s["income"] == "158000.00"  # 150000 + 5000 возврат + 3000 в долг
    assert s["expense"] == "9200.00"  # копилка не расход
    cats = {c["code"] for c in client.get(f"{API}/categories").json()}
    assert {"legacy_cafe", "legacy_smoke", "legacy_reimburse", "legacy_borrow"} <= cats

    txs = client.get(f"{API}/transactions?q=по работе").json()["items"]
    assert len(txs) == 1 and txs[0]["source"] == "legacy"
    goals_reserved = client.get(f"{API}/dashboard").json()["reserved_for_goals"]
    assert goals_reserved == f"{piggy_expected}.00"
    assert client.get(f"{API}/system/integrity").json()["ok"]


def test_reimport_is_idempotent(client):
    raw = backup()
    client.post(f"{API}/imports/koshelek", json={"backup": raw, "confirm": True})
    before = client.get(f"{API}/dashboard").json()["total_balance"]
    again = client.post(f"{API}/imports/koshelek", json={"backup": raw, "confirm": True}).json()["result"]
    assert again["created"] == 0
    assert client.get(f"{API}/dashboard").json()["total_balance"] == before
    # новые записи в более свежей копии добавляются, старые не дублируются
    raw2 = backup([{"id": "a12", "t": T0 + 11 * DAY, "k": "out", "a": 100, "c": "food"}])
    pv = client.post(f"{API}/imports/koshelek", json={"backup": raw2}).json()["preview"]
    assert pv["to_import"] == 1 and pv["already_imported"] == 10
    r3 = client.post(f"{API}/imports/koshelek", json={"backup": raw2, "confirm": True}).json()["result"]
    assert r3["created"] == 1


def test_bad_backup(client):
    for raw in ["не json", "[]", '{"e": 5}']:
        r = client.post(f"{API}/imports/koshelek", json={"backup": raw})
        assert r.status_code == 422 and r.json()["error"] == "bad_backup"
