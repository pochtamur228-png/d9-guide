from datetime import date

API = "/api/v1"


def seed(mk, cat):
    k = mk.wallet("Kaspi", opening="100000")
    c = mk.wallet("Наличные", type="cash", opening="5000")
    # октябрь 2026
    mk.tx(kind="income", amount="200000", wallet_id=k["id"], category_id=cat["salary"],
          occurred_at="2026-10-05T10:00:00+05:00")
    mk.tx(kind="expense", amount="40000", wallet_id=k["id"], category_id=cat["food"],
          occurred_at="2026-10-10T10:00:00+05:00")
    # ноябрь 2026
    mk.tx(kind="income", amount="300000", wallet_id=k["id"], category_id=cat["salary"],
          occurred_at="2026-11-05T10:00:00+05:00")
    mk.tx(kind="expense", amount="60000", wallet_id=k["id"], category_id=cat["food"],
          occurred_at="2026-11-06T10:00:00+05:00", description="Magnum")
    mk.tx(kind="expense", amount="20000", wallet_id=c["id"], category_id=cat["transport"],
          occurred_at="2026-11-07T10:00:00+05:00")
    mk.tx(kind="expense", amount="15000", wallet_id=k["id"], category_id=cat["food"],
          occurred_at="2026-11-30T23:30:00+05:00")  # = 18:30 UTC, всё ещё ноябрь в Алматы
    mk.tx(kind="transfer", amount="50000", wallet_id=k["id"], to_wallet_id=c["id"],
          occurred_at="2026-11-08T10:00:00+05:00")
    # 1 декабря 00:30 по Алматы = 30 ноября 19:30 UTC → декабрь
    mk.tx(kind="expense", amount="999", wallet_id=c["id"], category_id=cat["food"],
          occurred_at="2026-12-01T00:30:00+05:00")
    return k, c


def test_month_summary_and_comparison(client, mk, cat):
    seed(mk, cat)
    s = client.get(f"{API}/analytics/summary?period=month&date=2026-11-15").json()
    assert (s["start"], s["end"]) == ("2026-11-01", "2026-11-30")
    assert s["income"] == "300000.00"
    assert s["expense"] == "95000.00"  # перевод 50000 не учтён, декабрьские 999 тоже
    assert s["net"] == "205000.00"
    assert s["savings_rate"] == 68.3
    assert s["largest_expense"]["amount"] == "60000.00"
    assert s["largest_expense"]["description"] == "Magnum"
    assert s["top_category"]["code"] == "food" and s["top_category"]["amount"] == "75000.00"
    p = s["previous"]
    assert (p["income"], p["expense"]) == ("200000.00", "40000.00")
    assert p["income_change_pct"] == 50.0 and p["expense_change_pct"] == 137.5


def test_avg_daily_expense_past_month(client, mk, cat):
    seed(mk, cat)
    s = client.get(f"{API}/analytics/summary?period=month&date=2026-10-01").json()
    assert s["days_elapsed"] == 31
    assert s["avg_daily_expense"] == "1290.32"  # 40000 / 31, округление вниз до тиына


def test_timezone_boundary(client, mk, cat):
    seed(mk, cat)
    dec = client.get(f"{API}/analytics/summary?period=day&date=2026-12-01").json()
    assert dec["expense"] == "999.00"
    nov30 = client.get(f"{API}/analytics/summary?period=day&date=2026-11-30").json()
    assert nov30["expense"] == "15000.00"


def test_week_starts_monday(client, mk, cat):
    seed(mk, cat)
    s = client.get(f"{API}/analytics/summary?period=week&date=2026-11-07").json()
    assert (s["start"], s["end"]) == ("2026-11-02", "2026-11-08")
    assert s["expense"] == "80000.00"


def test_timeseries(client, mk, cat):
    seed(mk, cat)
    ts = client.get(f"{API}/analytics/timeseries?period=month&date=2026-11-01").json()
    assert ts["bucket"] == "day" and len(ts["points"]) == 30
    by = {p["date"]: p for p in ts["points"]}
    assert by["2026-11-05"]["income"] == "300000.00"
    assert by["2026-11-08"]["expense"] == "0.00"  # день перевода
    year = client.get(f"{API}/analytics/timeseries?period=year&date=2026-06-01").json()
    assert len(year["points"]) == 12
    m = {p["date"]: p for p in year["points"]}
    assert m["2026-10-01"]["expense"] == "40000.00"
    assert m["2026-11-01"]["expense"] == "95000.00"
    assert m["2026-12-01"]["expense"] == "999.00"


def test_categories_breakdown(client, mk, cat):
    seed(mk, cat)
    r = client.get(f"{API}/analytics/categories?period=month&date=2026-11-01").json()
    assert r["total"] == "95000.00"
    assert [(i["code"], i["amount"], i["share_pct"]) for i in r["items"]] == [
        ("food", "75000.00", 78.9), ("transport", "20000.00", 21.1)]
    inc = client.get(f"{API}/analytics/categories?period=month&date=2026-11-01&kind=income").json()
    assert inc["items"][0]["code"] == "salary"


def test_wallet_comparison(client, mk, cat):
    k, c = seed(mk, cat)
    r = client.get(f"{API}/analytics/wallets?period=month&date=2026-11-01").json()
    by = {i["wallet_id"]: i for i in r["items"]}
    assert by[k["id"]]["transfers_out"] == "50000.00" and by[k["id"]]["expense"] == "75000.00"
    assert by[c["id"]]["transfers_in"] == "50000.00" and by[c["id"]]["expense"] == "20000.00"


def test_balance_dynamics(client, mk, cat):
    seed(mk, cat)
    r = client.get(f"{API}/analytics/balance?period=month&date=2026-11-01").json()
    assert r["start_balance"] == "265000.00"  # 105000 + 200000 − 40000
    by = {p["date"]: p["balance"] for p in r["points"]}
    assert by["2026-11-05"] == "565000.00"
    assert by["2026-11-08"] == "485000.00"  # перевод не меняет капитал
    assert by["2026-11-30"] == "470000.00"


def test_dashboard(client, mk, cat):
    seed(mk, cat)
    d = client.get(f"{API}/dashboard?period=month").json()
    assert d["total_balance"] == "469001.00"
    assert d["available"] == d["total_balance"]
    assert len(d["wallets"]) == 2
    assert d["recent_transactions"][0]["occurred_at"].startswith("2026-12-01")
    assert all(t["status"] == "posted" for t in d["recent_transactions"])


def test_empty_data_has_no_fake_numbers(client):
    s = client.get(f"{API}/analytics/summary?period=month").json()
    assert s["income"] == "0.00" and s["savings_rate"] is None
    assert s["largest_expense"] is None and s["top_category"] is None
    assert s["previous"]["income_change_pct"] is None
    assert date.fromisoformat(s["start"]).day == 1
