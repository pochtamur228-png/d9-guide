"""Критические финансовые правила из ТЗ (раздел 7)."""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.db import get_engine

API = "/api/v1"


def net_worth(client):
    return client.get(f"{API}/dashboard").json()["total_balance"]


def test_income_expense_balances(client, mk, cat):
    kaspi = mk.wallet("Kaspi Gold", opening="10000")
    mk.tx(kind="income", amount="300000", wallet_id=kaspi["id"], category_id=cat["salary"], description="Зарплата")
    mk.tx(kind="expense", amount="4500", wallet_id=kaspi["id"], category_id=cat["food"], description="Продукты")
    assert mk.balance(kaspi["id"]) == "305500.00"


def test_transfer_is_not_income_or_expense_and_keeps_net_worth(client, mk, cat):
    kaspi = mk.wallet("Kaspi", opening="50000")
    cash = mk.wallet("Наличные", type="cash", opening="1000")
    before = net_worth(client)
    s0 = client.get(f"{API}/analytics/summary?period=month").json()
    t = mk.tx(kind="transfer", amount="20000", wallet_id=kaspi["id"], to_wallet_id=cash["id"])
    assert t["amount"] == "20000.00" and t["to_wallet_id"] == cash["id"]
    assert mk.balance(kaspi["id"]) == "30000.00"
    assert mk.balance(cash["id"]) == "21000.00"
    assert net_worth(client) == before == "51000.00"
    s1 = client.get(f"{API}/analytics/summary?period=month").json()
    assert (s1["income"], s1["expense"]) == (s0["income"], s0["expense"]) == ("0.00", "0.00")


def test_transfer_validation(client, mk):
    a = mk.wallet("A", opening="100")
    mk.tx(expect=422, kind="transfer", amount="10", wallet_id=a["id"], to_wallet_id=a["id"])
    mk.tx(expect=422, kind="transfer", amount="10", wallet_id=a["id"])
    mk.tx(expect=404, kind="transfer", amount="10", wallet_id=a["id"], to_wallet_id=999)


def test_cross_currency_transfer(client, mk):
    kzt = mk.wallet("Kaspi", opening="100000")
    usd = mk.wallet("USD", type="savings", currency="USD")
    r = client.post(f"{API}/transactions", json={"kind": "transfer", "amount": "50000", "wallet_id": kzt["id"],
                                                  "to_wallet_id": usd["id"]})
    assert r.status_code == 422 and r.json()["error"] == "to_amount_required"
    mk.tx(kind="transfer", amount="50000", wallet_id=kzt["id"], to_wallet_id=usd["id"], to_amount="100")
    assert mk.balance(kzt["id"]) == "50000.00"
    assert mk.balance(usd["id"]) == "100.00"
    d = client.get(f"{API}/dashboard").json()
    assert d["total_balance"] == "50000.00"  # без выдуманной конвертации
    assert d["other_currencies"] == {"USD": "100.00"}


def test_amount_rules(client, mk, cat):
    w = mk.wallet("W")
    for bad in ["0", "-5", "1.234", "abc"]:
        mk.tx(expect=422, kind="expense", amount=bad, wallet_id=w["id"], category_id=cat["food"])
    r = client.post(f"{API}/transactions", json={"kind": "expense", "amount": 4500.5, "wallet_id": w["id"],
                                                  "category_id": cat["food"]})
    assert r.status_code == 422  # float запрещён


def test_category_rules(client, mk, cat):
    w = mk.wallet("W")
    mk.tx(expect=422, kind="expense", amount="10", wallet_id=w["id"])  # без категории
    mk.tx(expect=422, kind="expense", amount="10", wallet_id=w["id"], category_id=cat["salary"])  # не тот вид
    mk.tx(expect=422, kind="transfer", amount="10", wallet_id=w["id"], to_wallet_id=w["id"], category_id=cat["food"])


def test_edit_recalculates_balances_and_reports(client, mk, cat):
    a = mk.wallet("A", opening="10000")
    b = mk.wallet("B", opening="0")
    t = mk.tx(kind="expense", amount="1000", wallet_id=a["id"], category_id=cat["food"])
    r = client.put(f"{API}/transactions/{t['id']}", json={
        "kind": "expense", "amount": "2500", "wallet_id": b["id"], "category_id": cat["transport"],
        "version": t["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    assert mk.balance(a["id"]) == "10000.00"
    assert mk.balance(b["id"]) == "-2500.00"
    cats = client.get(f"{API}/analytics/categories?period=month").json()["items"]
    assert [(c["code"], c["amount"]) for c in cats] == [("transport", "2500.00")]
    # изменение вида: расход → перевод
    r = client.put(f"{API}/transactions/{t['id']}", json={
        "kind": "transfer", "amount": "500", "wallet_id": a["id"], "to_wallet_id": b["id"], "version": 2})
    assert r.status_code == 200, r.text
    assert (mk.balance(a["id"]), mk.balance(b["id"])) == ("9500.00", "500.00")
    assert client.get(f"{API}/analytics/summary?period=month").json()["expense"] == "0.00"


def test_version_conflict(client, mk, cat):
    w = mk.wallet("W", opening="100")
    t = mk.tx(kind="expense", amount="10", wallet_id=w["id"], category_id=cat["food"])
    body = {"kind": "expense", "amount": "20", "wallet_id": w["id"], "category_id": cat["food"], "version": 1}
    assert client.put(f"{API}/transactions/{t['id']}", json=body).status_code == 200
    r = client.put(f"{API}/transactions/{t['id']}", json={**body, "amount": "30"})
    assert r.status_code == 409 and r.json()["error"] == "version_conflict"
    assert mk.balance(w["id"]) == "80.00"


def test_void_and_restore(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    t = mk.tx(kind="expense", amount="300", wallet_id=w["id"], category_id=cat["food"])
    r = client.delete(f"{API}/transactions/{t['id']}")
    assert r.status_code == 200 and r.json()["status"] == "voided"
    assert mk.balance(w["id"]) == "1000.00"
    assert client.get(f"{API}/transactions").json()["items"] == []
    assert len(client.get(f"{API}/transactions?include_voided=true").json()["items"]) == 1
    assert client.delete(f"{API}/transactions/{t['id']}").status_code == 200  # идемпотентно
    edit = client.put(f"{API}/transactions/{t['id']}", json={
        "kind": "expense", "amount": "1", "wallet_id": w["id"], "category_id": cat["food"], "version": 2})
    assert edit.status_code == 409
    assert client.post(f"{API}/transactions/{t['id']}/restore").json()["status"] == "posted"
    assert mk.balance(w["id"]) == "700.00"
    actions = [a["action"] for a in client.get(f"{API}/transactions/{t['id']}/audit").json()]
    assert actions == ["create", "void", "restore"]


def test_no_orphans_after_void(client, mk, cat):
    a, b = mk.wallet("A", opening="100"), mk.wallet("B")
    t = mk.tx(kind="transfer", amount="50", wallet_id=a["id"], to_wallet_id=b["id"])
    client.delete(f"{API}/transactions/{t['id']}")
    with get_engine().connect() as c:
        orphans = c.execute(text("SELECT count(*) FROM transaction_entries e LEFT JOIN transactions t "
                                 "ON t.id = e.transaction_id WHERE t.id IS NULL")).scalar()
        assert orphans == 0
        assert c.execute(text("SELECT count(*) FROM transaction_entries")).scalar() == 2


def test_idempotency_key(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    h = {"Idempotency-Key": "bot-abc-1"}
    t1 = mk.tx(headers=h, kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    t2 = mk.tx(headers=h, kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    assert t1["id"] == t2["id"]
    assert mk.balance(w["id"]) == "900.00"


def test_audit_log(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    t = mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"], description="а")
    client.put(f"{API}/transactions/{t['id']}", json={
        "kind": "expense", "amount": "150", "wallet_id": w["id"], "category_id": cat["food"],
        "description": "б", "version": 1})
    log = client.get(f"{API}/transactions/{t['id']}/audit").json()
    assert [x["action"] for x in log] == ["create", "update"]
    assert log[1]["before"]["entries"][0]["amount_minor"] == -10000
    assert log[1]["after"]["entries"][0]["amount_minor"] == -15000
    assert log[1]["before"]["description"] == "а" and log[1]["after"]["description"] == "б"


def test_noop_edit_does_not_bump_version(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    t = mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"],
              occurred_at="2026-11-05T10:00:00+05:00")
    r = client.put(f"{API}/transactions/{t['id']}", json={
        "kind": "expense", "amount": "100", "wallet_id": w["id"], "category_id": cat["food"],
        "occurred_at": "2026-11-05T10:00:00+05:00", "version": 1})
    assert r.json()["version"] == 1
    assert len(client.get(f"{API}/transactions/{t['id']}/audit").json()) == 1


def test_audit_log_is_append_only(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    for sql in ["UPDATE transaction_audit_log SET actor = 'system'", "DELETE FROM transaction_audit_log",
                "TRUNCATE transaction_audit_log CASCADE"]:
        with pytest.raises(Exception, match="append-only"):
            with get_engine().begin() as c:
                c.execute(text(sql))


def test_db_trigger_rejects_unbalanced_transfer(client, mk):
    """Даже в обход сервиса база не даст записать перевод, который создаёт деньги из воздуха."""
    a, b = mk.wallet("A"), mk.wallet("B")
    with pytest.raises(Exception, match="sum to zero"):
        with get_engine().begin() as c:
            tx = c.execute(text("INSERT INTO transactions (kind, occurred_at) VALUES ('transfer', now()) "
                                "RETURNING id")).scalar()
            c.execute(text("INSERT INTO transaction_entries (transaction_id, wallet_id, amount_minor, currency) "
                           "VALUES (:t, :a, -100, 'KZT'), (:t, :b, 500, 'KZT')"), {"t": tx, "a": a["id"], "b": b["id"]})


@pytest.mark.parametrize("kind,amounts,match", [
    ("income", [-100], "positive"),
    ("expense", [100], "negative"),
    ("expense", [-100, -100], "negative"),
    ("adjustment", [10, 20], "exactly one"),
])
def test_db_trigger_entry_shapes(client, mk, cat, kind, amounts, match):
    a = mk.wallet("A")
    cat_id = cat["salary"] if kind == "income" else cat["food"] if kind == "expense" else None
    with pytest.raises(Exception, match=match):
        with get_engine().begin() as c:
            tx = c.execute(text("INSERT INTO transactions (kind, occurred_at, category_id) VALUES (:k, now(), :c) "
                                "RETURNING id"), {"k": kind, "c": cat_id}).scalar()
            for amt in amounts:
                c.execute(text("INSERT INTO transaction_entries (transaction_id, wallet_id, amount_minor, currency) "
                               "VALUES (:t, :w, :a, 'KZT')"), {"t": tx, "w": a["id"], "a": amt})


def test_db_trigger_rejects_currency_mismatch(client, mk, cat):
    a = mk.wallet("A")
    with pytest.raises(Exception, match="currency"):
        with get_engine().begin() as c:
            tx = c.execute(text("INSERT INTO transactions (kind, occurred_at, category_id) "
                                "VALUES ('income', now(), :c) RETURNING id"), {"c": cat["salary"]}).scalar()
            c.execute(text("INSERT INTO transaction_entries (transaction_id, wallet_id, amount_minor, currency) "
                           "VALUES (:t, :w, 100, 'USD')"), {"t": tx, "w": a["id"]})


def test_db_trigger_rejects_category_kind_mismatch(client, mk, cat):
    a = mk.wallet("A")
    with pytest.raises(Exception, match="category kind"):
        with get_engine().begin() as c:
            tx = c.execute(text("INSERT INTO transactions (kind, occurred_at, category_id) "
                                "VALUES ('income', now(), :c) RETURNING id"), {"c": cat["food"]}).scalar()
            c.execute(text("INSERT INTO transaction_entries (transaction_id, wallet_id, amount_minor, currency) "
                           "VALUES (:t, :w, 100, 'KZT')"), {"t": tx, "w": a["id"]})


def test_integrity_report(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    assert client.get(f"{API}/system/integrity").json() == {"ok": True, "mismatches": []}
    with get_engine().begin() as c:
        c.execute(text("UPDATE wallets SET current_balance_minor = 1"))
    rep = client.get(f"{API}/system/integrity").json()
    assert rep["ok"] is False and rep["mismatches"][0]["expected"] == "900.00"


def test_many_operations_keep_cache_consistent(client, mk, cat):
    a, b, c_ = mk.wallet("A", opening="100000"), mk.wallet("B"), mk.wallet("C", type="cash")
    ids = []
    for i in range(30):
        ids.append(mk.tx(kind="expense", amount=str(100 + i), wallet_id=a["id"], category_id=cat["food"])["id"])
        mk.tx(kind="transfer", amount="1000", wallet_id=a["id"], to_wallet_id=[b, c_][i % 2]["id"])
        mk.tx(kind="income", amount="777.77", wallet_id=b["id"], category_id=cat["freelance"])
    for t in ids[::3]:
        client.delete(f"{API}/transactions/{t}")
    assert client.get(f"{API}/system/integrity").json()["ok"] is True
    total = sum(Decimal(mk.balance(w["id"])) for w in (a, b, c_))
    expected_spent = sum(100 + i for i in range(30)) - sum(100 + i for i in range(0, 30, 3))
    assert total == Decimal(100000 - expected_spent) + 30 * Decimal("777.77")
