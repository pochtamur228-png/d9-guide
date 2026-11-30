API = "/api/v1"


def test_create_list_and_no_secrets(client, mk):
    w = mk.wallet("Kaspi Gold", opening="12 500,50", aliases=["Каспи", "kaspi", "каспи"])
    assert w["current_balance"] == "12500.50"
    assert w["aliases"] == ["каспи", "kaspi"]
    assert set(w) == {"id", "name", "type", "currency", "opening_balance", "current_balance", "aliases",
                      "sort_order", "is_active", "created_at", "archived_at"}
    r = client.post(f"{API}/wallets", json={"name": "X", "type": "card", "card_number": "4400 0000 0000 0000"})
    assert r.status_code == 422  # лишние поля (номер карты и т.п.) не принимаются


def test_unique_name(client, mk):
    mk.wallet("Kaspi")
    assert client.post(f"{API}/wallets", json={"name": "kaspi", "type": "card"}).status_code == 409


def test_opening_balance_change_recalculates(client, mk, cat):
    w = mk.wallet("W", opening="1000")
    mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    r = client.patch(f"{API}/wallets/{w['id']}", json={"opening_balance": "5000"})
    assert r.json()["current_balance"] == "4900.00"


def test_currency_locked(client, mk):
    w = mk.wallet("W")
    assert client.patch(f"{API}/wallets/{w['id']}", json={"currency": "USD"}).status_code == 422


def test_archive_rules_and_history_kept(client, mk, cat):
    w = mk.wallet("Old card", opening="100")
    t = mk.tx(kind="expense", amount="100", wallet_id=w["id"], category_id=cat["food"])
    other = mk.wallet("Other", opening="5")
    mk.tx(kind="transfer", amount="5", wallet_id=other["id"], to_wallet_id=w["id"])
    r = client.post(f"{API}/wallets/{w['id']}/archive")
    assert r.status_code == 409 and r.json()["error"] == "balance_not_zero"
    mk.tx(kind="expense", amount="5", wallet_id=w["id"], category_id=cat["other_expense"])
    r = client.post(f"{API}/wallets/{w['id']}/archive")
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert w["id"] not in [x["id"] for x in client.get(f"{API}/wallets").json()]
    assert w["id"] in [x["id"] for x in client.get(f"{API}/wallets?include_archived=true").json()]
    assert client.get(f"{API}/transactions/{t['id']}").status_code == 200  # история на месте
    assert len(client.get(f"{API}/transactions?wallet_id={w['id']}").json()["items"]) == 3
    mk.tx(expect=422, kind="expense", amount="1", wallet_id=w["id"], category_id=cat["food"])
    # старую операцию по архивному кошельку можно поправить (сумму), не меняя кошелёк
    r = client.put(f"{API}/transactions/{t['id']}", json={"kind": "expense", "amount": "100",
                   "wallet_id": w["id"], "category_id": cat["food"], "description": "уточнил", "version": 1})
    assert r.status_code == 200
    assert client.post(f"{API}/wallets/{w['id']}/unarchive").json()["is_active"] is True


def test_reconcile_preview_then_confirm(client, mk, cat):
    w = mk.wallet("Наличные", type="cash", opening="10000")
    mk.tx(kind="expense", amount="2000", wallet_id=w["id"], category_id=cat["food"])
    r = client.post(f"{API}/wallets/{w['id']}/reconcile", json={"actual": "7500"}).json()
    assert (r["calculated"], r["actual"], r["difference"], r["confirmed"]) == ("8000.00", "7500.00", "-500.00", False)
    assert r["adjustment_transaction_id"] is None
    assert mk.balance(w["id"]) == "8000.00"  # без подтверждения ничего не меняется
    assert client.get(f"{API}/wallets/{w['id']}/reconciliations").json() == []

    r = client.post(f"{API}/wallets/{w['id']}/reconcile", json={"actual": "7500", "confirm": True}).json()
    assert r["confirmed"] and r["adjustment_transaction_id"]
    assert mk.balance(w["id"]) == "7500.00"
    adj = client.get(f"{API}/transactions/{r['adjustment_transaction_id']}").json()
    assert adj["kind"] == "adjustment" and adj["amount"] == "-500.00"
    s = client.get(f"{API}/analytics/summary?period=month").json()
    assert s["expense"] == "2000.00"  # корректировка — не расход
    assert s["adjustments"] == "-500.00"
    hist = client.get(f"{API}/wallets/{w['id']}/reconciliations").json()
    assert len(hist) == 1 and hist[0]["difference"] == "-500.00"


def test_reconcile_no_difference(client, mk):
    w = mk.wallet("W", opening="100")
    r = client.post(f"{API}/wallets/{w['id']}/reconcile", json={"actual": "100", "confirm": True}).json()
    assert r["difference"] == "0.00" and r["adjustment_transaction_id"] is None and r["reconciliation_id"]


def test_settings_patch(client):
    r = client.patch(f"{API}/settings", json={"theme": "dark", "large_expense_threshold": "75000"})
    assert r.status_code == 200
    assert r.json()["theme"] == "dark" and r.json()["large_expense_threshold"] == "75000.00"
    assert client.get(f"{API}/me").json()["settings"]["theme"] == "dark"
    assert client.patch(f"{API}/settings", json={"theme": "pink"}).status_code == 422


def test_custom_category(client, mk):
    r = client.post(f"{API}/categories", json={"name": "Кафе", "kind": "expense", "icon": "☕"})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.post(f"{API}/categories", json={"name": "кафе", "kind": "expense"}).status_code == 409
    w = mk.wallet("W", opening="100")
    mk.tx(kind="expense", amount="10", wallet_id=w["id"], category_id=cid)
    client.patch(f"{API}/categories/{cid}", json={"is_archived": True})
    mk.tx(expect=422, kind="expense", amount="10", wallet_id=w["id"], category_id=cid)
