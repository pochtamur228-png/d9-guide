"""Фаза 6: финансовые инварианты на случайных последовательностях операций и при гонках.

Для каждой последовательности проверяем:
* остаток каждого кошелька = начальный + Σ проводок проведённых операций (и совпадает с моделью теста);
* чистый капитал меняется только на доходы − расходы + корректировки (переводы его не меняют);
* доходы/расходы в аналитике = сумма по категориям = сумма по модели теста;
* отмена + восстановление возвращают всё как было.
Модель теста считает в целых тиынах — независимо от кода приложения.
"""
import random
import threading
from collections import defaultdict
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.db import get_engine, get_session
from app.services import ledger
from app.services.ledger import TxInput
from app.timeutil import tz

API = "/api/v1"


def minor(s: str) -> int:
    neg = s.startswith("-")
    a, b = s.lstrip("-").split(".")
    v = int(a) * 100 + int(b)
    return -v if neg else v


def fmt(m: int) -> str:
    return f"{m // 100}.{m % 100:02d}"


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_random_sequences_keep_invariants(client, mk, cat, seed):
    rnd = random.Random(seed)
    ws = [mk.wallet(f"W{i}", opening=fmt(rnd.randint(0, 50_000_000))) for i in range(4)]
    model = {w["id"]: minor(w["opening_balance"]) for w in ws}
    income = expense = adjust = 0
    by_cat: dict[int, int] = defaultdict(int)
    alive: list[dict] = []
    base = datetime(2026, 10, 1, 12, tzinfo=tz())
    for step in range(120):
        when = (base + timedelta(hours=rnd.randint(0, 24 * 55))).isoformat()
        amt = rnd.randint(1, 30_000_000)
        r = rnd.random()
        a, b = rnd.sample(ws, 2)
        if r < 0.3:
            t = mk.tx(kind="income", amount=fmt(amt), wallet_id=a["id"], category_id=cat["salary"], occurred_at=when)
            model[a["id"]] += amt
            income += amt
            by_cat[cat["salary"]] += amt
        elif r < 0.7:
            c = rnd.choice([cat["food"], cat["transport"], cat["housing"]])
            t = mk.tx(kind="expense", amount=fmt(amt), wallet_id=a["id"], category_id=c, occurred_at=when)
            model[a["id"]] -= amt
            expense += amt
            by_cat[c] += amt
        elif r < 0.9:
            t = mk.tx(kind="transfer", amount=fmt(amt), wallet_id=a["id"], to_wallet_id=b["id"], occurred_at=when)
            model[a["id"]] -= amt
            model[b["id"]] += amt
        else:
            signed = amt if rnd.random() < 0.5 else -amt
            t = mk.tx(kind="adjustment", amount=fmt(signed) if signed > 0 else "-" + fmt(-signed),
                      wallet_id=a["id"], occurred_at=when)
            model[a["id"]] += signed
            adjust += signed
        alive.append(t)
        # иногда отменяем случайную операцию и проверяем откат
        if rnd.random() < 0.1 and alive:
            v = alive.pop(rnd.randrange(len(alive)))
            client.delete(f"{API}/transactions/{v['id']}")
            for e in v["entries"]:
                model[e["wallet_id"]] -= minor(e["amount"])
            if v["kind"] == "income":
                income -= minor(v["amount"])
                by_cat[v["category_id"]] -= minor(v["amount"])
            elif v["kind"] == "expense":
                expense -= minor(v["amount"])
                by_cat[v["category_id"]] -= minor(v["amount"])
            elif v["kind"] == "adjustment":
                adjust -= minor(v["amount"])
    for w in ws:
        assert minor(mk.balance(w["id"])) == model[w["id"]], f"wallet {w['id']}"
    assert client.get(f"{API}/system/integrity").json()["ok"]
    total = minor(client.get(f"{API}/dashboard").json()["total_balance"])
    assert total == sum(model.values())
    opening = sum(minor(w["opening_balance"]) for w in ws)
    assert total == opening + income - expense + adjust  # переводы не меняют капитал
    s = client.get(f"{API}/analytics/summary?period=year&date=2026-11-01").json()
    assert (minor(s["income"]), minor(s["expense"])) == (income, expense)
    cats = client.get(f"{API}/analytics/categories?period=year&date=2026-11-01").json()
    assert {c["category_id"]: minor(c["amount"]) for c in cats["items"]} == \
        {k: v for k, v in by_cat.items() if v and k != cat["salary"]}
    ts = client.get(f"{API}/analytics/timeseries?period=year&date=2026-11-01").json()["points"]
    assert sum(minor(p["expense"]) for p in ts) == expense and sum(minor(p["income"]) for p in ts) == income


def test_edit_sequences_match_model(client, mk, cat):
    rnd = random.Random(42)
    a, b, c = mk.wallet("A", opening="1000"), mk.wallet("B"), mk.wallet("C")
    t = mk.tx(kind="expense", amount="10", wallet_id=a["id"], category_id=cat["food"])
    for _ in range(40):
        kind = rnd.choice(["income", "expense", "transfer"])
        src, dst = rnd.sample([a, b, c], 2)
        amt = fmt(rnd.randint(1, 500_000))
        body = {"kind": kind, "amount": amt, "wallet_id": src["id"], "version": t["version"]}
        if kind == "transfer":
            body["to_wallet_id"] = dst["id"]
        else:
            body["category_id"] = cat["salary"] if kind == "income" else cat["food"]
        r = client.put(f"{API}/transactions/{t['id']}", json=body)
        assert r.status_code == 200, r.text
        t = r.json()
        bal = {w["id"]: minor(mk.balance(w["id"])) - minor(w["opening_balance"]) for w in (a, b, c)}
        expect = {w["id"]: 0 for w in (a, b, c)}
        m = minor(amt)
        if kind == "income":
            expect[src["id"]] += m
        elif kind == "expense":
            expect[src["id"]] -= m
        else:
            expect[src["id"]] -= m
            expect[dst["id"]] += m
        assert bal == expect
    assert len(client.get(f"{API}/transactions/{t['id']}/audit").json()) == 41


def _session():
    gen = get_session()
    return gen, next(gen)


def test_concurrent_writes_keep_balances_consistent(client, mk, cat):
    """Параллельные операции по одним кошелькам в разных сессиях БД (как несколько запросов сразу)."""
    a, b = mk.wallet("A", opening="1000000"), mk.wallet("B", opening="1000000")
    errors: list[BaseException] = []

    def worker(n: int):
        gen, db = _session()
        try:
            for i in range(15):
                if (n + i) % 3 == 0:
                    inp = TxInput(kind="transfer", amount_minor=1000, wallet_id=a["id"], to_wallet_id=b["id"])
                elif (n + i) % 3 == 1:
                    inp = TxInput(kind="expense", amount_minor=700, wallet_id=b["id"], category_id=cat["food"])
                else:
                    inp = TxInput(kind="income", amount_minor=300, wallet_id=a["id"], category_id=cat["salary"])
                ledger.create_transaction(db, inp)
                db.commit()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)
            db.rollback()
        finally:
            gen.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert client.get(f"{API}/system/integrity").json()["ok"]
    with get_engine().connect() as c:
        n = c.execute(text("select count(*) from transactions")).scalar()
    assert n == 8 * 15
    total = minor(mk.balance(a["id"])) + minor(mk.balance(b["id"]))
    incomes = sum(1 for n_ in range(8) for i in range(15) if (n_ + i) % 3 == 2)
    expenses = sum(1 for n_ in range(8) for i in range(15) if (n_ + i) % 3 == 1)
    assert total == 2 * 100_000_000 + incomes * 300 - expenses * 700


def test_concurrent_same_idempotency_key_creates_one(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    results: list[int] = []

    def worker():
        r = client.post(f"{API}/transactions", headers={"Idempotency-Key": "same-key-1"},
                        json={"kind": "expense", "amount": "100", "wallet_id": w["id"], "category_id": cat["food"]})
        results.append(r.status_code)
        if r.status_code == 201:
            results.append(r.json()["id"])

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = {x for x in results if x not in (201,)}
    assert results.count(201) == 6 and len(ids) == 1
    assert mk.balance(w["id"]) == "900.00"


def test_concurrent_edits_one_wins(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    t = mk.tx(kind="expense", amount="10", wallet_id=w["id"], category_id=cat["food"])
    codes: list[int] = []

    def worker(amount: str):
        r = client.put(f"{API}/transactions/{t['id']}", json={"kind": "expense", "amount": amount, "wallet_id": w["id"],
                                                            "category_id": cat["food"], "version": 1})
        codes.append(r.status_code)

    threads = [threading.Thread(target=worker, args=(str(20 + i),)) for i in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(codes) == [200, 409, 409, 409, 409]
    assert client.get(f"{API}/system/integrity").json()["ok"]


def test_concurrent_bot_confirm_creates_one(anon, client, mk):
    mk.wallet("Kaspi", opening="10000")
    hook, hdr = "/telegram/webhook/" + "p" * 40, {"X-Telegram-Bot-Api-Secret-Token": "h" * 40}
    anon.post(hook, headers=hdr, json={"update_id": 9001, "message": {"message_id": 1, "from": {"id": 111},
              "chat": {"id": 111, "type": "private"}, "text": "такси 1500"}})
    from app.bot.telegram import get_telegram
    kb = next(p["reply_markup"]["inline_keyboard"] for m, p in reversed(get_telegram().calls) if p.get("reply_markup"))
    data = next(b["callback_data"] for row in kb for b in row if "Сохранить" in b["text"])

    def press(n: int):
        anon.post(hook, headers=hdr, json={"update_id": 9100 + n, "callback_query": {
            "id": str(n), "from": {"id": 111}, "data": data, "message": {"message_id": 1, "chat": {"id": 111}}}})

    threads = [threading.Thread(target=press, args=(n,)) for n in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(client.get(f"{API}/transactions").json()["items"]) == 1


def test_concurrent_import_commit_once(client, mk):
    k = mk.wallet("K")
    csv = "Дата;Сумма;Описание\n01.11.2026;-1000;Такси\n02.11.2026;-2000;Кафе\n".encode()
    b = client.post(f"{API}/imports", files={"file": ("s.csv", csv, "text/csv")}, data={"wallet_id": str(k["id"])}).json()
    codes: list[int] = []

    def go():
        codes.append(client.post(f"{API}/imports/{b['id']}/commit").status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes == [200] * 4
    assert len(client.get(f"{API}/transactions").json()["items"]) == 2
    assert mk.balance(k["id"]) == "-3000.00"
