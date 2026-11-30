"""Импорт выписок CSV/XLSX: предпросмотр, дубли, переводы, подтверждение."""
import io
from datetime import datetime

import pytest
from openpyxl import Workbook

from app.services.statement import parse_amount, parse_date
from tests.test_analytics import API

KASPI_LIKE = """Выписка по карте Kaspi Gold за период 01.11.26 - 10.11.26;;;
Дата;Сумма;Операция;Детали
01.11.26;+ 300 000,00 ₸;Пополнение;Зарплата ТОО Ромашка
02.11.26;- 4 500,00 ₸;Покупка;Magnum Cash&Carry
02.11.26;- 900,00 ₸;Покупка;Кофейня
02.11.26;- 900,00 ₸;Покупка;Кофейня
03.11.26;- 1 500,00 ₸;Покупка;Яндекс Такси
04.11.26;- 20 000,00 ₸;Перевод;Перевод на свой счёт
Итого;;;
"""


def kaspi_bytes(text=KASPI_LIKE):
    """Excel в России/Казахстане часто сохраняет CSV в cp1251 — там нет символа ₸."""
    return text.replace("₸", "KZT").encode("cp1251")


def upload(client, content, name, wallet_id):
    return client.post(f"{API}/imports", files={"file": (name, content, "text/csv")}, data={"wallet_id": str(wallet_id)})


def txs(client):
    return client.get(f"{API}/transactions?limit=200").json()["items"]


@pytest.mark.parametrize("raw,minor", [("- 1 234,56 ₸", -123456), ("(1,234.56)", -123456), ("+5 000", 500000),
                                       ("1.500", 150000), ("1,234,567.89", 123456789), ("1.234.567,89", 123456789),
                                       ("4500 KZT", 450000), ("−300", -30000), ("12,5", 1250)])
def test_parse_amount(raw, minor):
    assert parse_amount(raw) == minor


@pytest.mark.parametrize("raw", ["", "abc", "0,00", "-"])
def test_parse_amount_rejects(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_parse_date_date_only_is_noon_almaty():
    d = parse_date("02.11.26", "%d.%m.%y")
    assert (d.year, d.month, d.day, d.hour) == (2026, 11, 2, 12) and d.utcoffset().total_seconds() == 5 * 3600


def test_preview_then_commit(client, mk, cat):
    k = mk.wallet("Kaspi Gold", opening="0")
    r = upload(client, kaspi_bytes(), "kaspi.csv", k["id"])
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["headers"] == ["Дата", "Сумма", "Операция", "Детали"]
    m = b["mapping"]
    assert (m["date_col"], m["amount_col"], m["date_format"], m["description_cols"]) == (0, 1, "%d.%m.%y", [2, 3])
    rows = b["rows"]
    assert len(rows) == 7 and b["error_rows"] == 1
    assert rows[-1]["error"] == "Не распознана дата" and rows[-1]["decision"] == "skip"
    by = {r["row_no"]: r for r in rows}
    assert by[1]["amount"] == "300000.00" and by[1]["kind"] == "income" and by[1]["category_id"] == cat["salary"]
    assert by[2]["category_id"] == cat["food"] and by[5]["category_id"] == cat["transport"]
    assert by[3]["decision"] == by[4]["decision"] == "import"  # два одинаковых кофе — не дубли друг друга
    assert txs(client) == []  # до подтверждения ничего не записано
    c = client.post(f"{API}/imports/{b['id']}/commit").json()
    assert c["status"] == "committed" and c["imported_rows"] == 6
    assert mk.balance(k["id"]) == "272200.00"
    items = txs(client)
    assert len(items) == 6 and {t["source"] for t in items} == {"import"}
    again = client.post(f"{API}/imports/{b['id']}/commit").json()
    assert again["imported_rows"] == 6 and len(txs(client)) == 6  # повтор ничего не дублирует
    assert client.get(f"{API}/system/integrity").json()["ok"]


def test_utf8_with_tenge_sign(client, mk):
    k = mk.wallet("Kaspi Gold")
    b = upload(client, KASPI_LIKE.encode("utf-8-sig"), "kaspi.csv", k["id"]).json()
    assert [r["amount"] for r in b["rows"][:2]] == ["300000.00", "-4500.00"]


def test_reupload_and_overlap_are_duplicates(client, mk):
    k = mk.wallet("Kaspi Gold")
    b = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    client.post(f"{API}/imports/{b['id']}/commit")
    again = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    assert again["same_file_imported_before"] is True
    ok_rows = [r for r in again["rows"] if not r["error"]]
    assert all(r["duplicate_reason"] == "Уже импортировано ранее" and r["decision"] == "skip" for r in ok_rows)
    # следующая выписка частично перекрывает прошлую
    overlap = KASPI_LIKE.replace("04.11.26;- 20 000,00 ₸;Перевод;Перевод на свой счёт",
                                 "04.11.26;- 20 000,00 ₸;Перевод;Перевод на свой счёт\n05.11.26;- 2 000,00 ₸;Покупка;Аптека")
    third = upload(client, kaspi_bytes(overlap), "kaspi2.csv", k["id"]).json()
    new = [r for r in third["rows"] if r["decision"] == "import"]
    assert [r["description"] for r in new] == ["Покупка · Аптека"]
    client.post(f"{API}/imports/{third['id']}/commit")
    assert len(txs(client)) == 7


def test_manual_duplicates_detected(client, mk, cat):
    k = mk.wallet("Kaspi Gold", opening="100000")
    mk.tx(kind="expense", amount="4500", wallet_id=k["id"], category_id=cat["food"],
          occurred_at="2026-11-02T18:00:00+05:00", description="Покупка · Magnum Cash&Carry")
    mk.tx(kind="expense", amount="1500", wallet_id=k["id"], category_id=cat["transport"],
          occurred_at="2026-11-03T09:00:00+05:00", description="такси до работы")
    b = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    by = {r["row_no"]: r for r in b["rows"]}
    assert by[2]["duplicate_reason"] == "Такая операция уже записана" and by[2]["decision"] == "skip"
    assert by[5]["duplicate_reason"].startswith("Похожая операция") and by[5]["decision"] == "skip"
    # владелец решил, что это не дубль — можно включить вручную
    r = client.patch(f"{API}/imports/{b['id']}/rows", json={"rows": [{"id": by[5]["id"], "decision": "import"}]})
    assert next(x for x in r.json()["rows"] if x["row_no"] == 5)["decision"] == "import"


def test_row_changes_transfer_and_category(client, mk, cat):
    k = mk.wallet("Kaspi Gold")
    dep = mk.wallet("Депозит", type="savings")
    b = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    by = {r["row_no"]: r for r in b["rows"]}
    r = client.patch(f"{API}/imports/{b['id']}/rows", json={"rows": [
        {"id": by[6]["id"], "kind": "transfer", "to_wallet_id": dep["id"]},
        {"id": by[3]["id"], "category_id": cat["entertainment"]},
        {"id": by[4]["id"], "decision": "skip"},
    ]})
    assert r.status_code == 200, r.text
    bad = client.patch(f"{API}/imports/{b['id']}/rows", json={"rows": [{"id": by[3]["id"], "category_id": cat["salary"]}]})
    assert bad.status_code == 422
    bad = client.patch(f"{API}/imports/{b['id']}/rows", json={"rows": [{"id": by[7]["id"], "decision": "import"}]})
    assert bad.status_code == 422  # строка с ошибкой
    client.post(f"{API}/imports/{b['id']}/commit")
    assert mk.balance(dep["id"]) == "20000.00"
    s = client.get(f"{API}/analytics/summary?period=month&date=2026-11-01").json()
    assert s["expense"] == "6900.00"  # перевод на депозит не расход, один кофе пропущен
    kinds = sorted(t["kind"] for t in txs(client))
    assert kinds.count("transfer") == 1


def test_split_columns_utf8_and_invert(client, mk):
    k = mk.wallet("Halyk")
    csv_text = "Date,Description,Debit,Credit\n2026-11-01,Salary,,250000.00\n2026-11-02,Small market,3200.50,\n"
    b = upload(client, csv_text.encode(), "halyk.csv", k["id"]).json()
    assert b["mapping"]["mode"] == "split"
    amounts = [r["amount"] for r in b["rows"]]
    assert amounts == ["250000.00", "-3200.50"]
    # режим «одна колонка», суммы расходов без минуса → invert
    csv2 = "Дата;Описание;Сумма списания\n01.11.2026;Такси;1500\n"
    b2 = upload(client, csv2.encode(), "x.csv", k["id"]).json()
    m = {**b2["mapping"], "amount_col": 2, "mode": "signed", "invert": True}
    r = client.put(f"{API}/imports/{b2['id']}/mapping", json=m).json()
    assert r["rows"][0]["amount"] == "-1500.00" and r["rows"][0]["kind"] == "expense"


def test_xlsx(client, mk, cat):
    k = mk.wallet("Freedom")
    wb = Workbook()
    ws = wb.active
    ws.append(["Отчёт по счёту"])
    ws.append(["Дата операции", "Описание", "Сумма"])
    ws.append([datetime(2026, 11, 3, 14, 30), "Аптека Europharma", -3500.0])
    ws.append([datetime(2026, 11, 4), "Кэшбэк", 1234.56])
    buf = io.BytesIO()
    wb.save(buf)
    b = client.post(f"{API}/imports", files={"file": ("f.xlsx", buf.getvalue(), "application/octet-stream")},
                    data={"wallet_id": str(k["id"])}).json()
    rows = b["rows"]
    assert rows[0]["amount"] == "-3500.00" and rows[0]["occurred_at"].startswith("2026-11-03T14:30")
    assert rows[0]["category_id"] == cat["healthcare"]
    assert rows[1]["amount"] == "1234.56" and rows[1]["occurred_at"].startswith("2026-11-04T12:00")


def test_bad_files(client, mk):
    k = mk.wallet("K")
    for name, body, code in [("a.pdf", b"%PDF", "pdf_unsupported"), ("a.xls", b"x", "xls_unsupported"),
                             ("a.doc", b"x", "bad_format"), ("a.csv", b"", "empty"), ("a.xlsx", b"nope", "bad_file"),
                             ("a.csv", "только;\n".encode(), "no_header")]:
        r = upload(client, body, name, k["id"])
        assert r.status_code == 422 and r.json()["error"] == code, (name, r.text)
    big = b"a;b\n" + b"1;2\n" * 1_400_000
    r = upload(client, big, "big.csv", k["id"])
    assert r.status_code == 422 and r.json()["error"] == "too_big"


def test_cancel_and_history(client, mk):
    k = mk.wallet("K")
    b = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    assert client.post(f"{API}/imports/{b['id']}/cancel").json()["status"] == "cancelled"
    assert client.get(f"{API}/imports/{b['id']}").json()["rows"] == []  # содержимое удалено
    assert client.post(f"{API}/imports/{b['id']}/commit").status_code == 409
    b2 = upload(client, kaspi_bytes(), "kaspi.csv", k["id"]).json()
    client.post(f"{API}/imports/{b2['id']}/commit")
    assert client.post(f"{API}/imports/{b2['id']}/cancel").status_code == 409
    hist = client.get(f"{API}/imports").json()
    assert [h["status"] for h in hist] == ["committed", "cancelled"]
    assert hist[0]["imported_rows"] == 6 and hist[0]["wallet"] == "K"


def test_archived_wallet_rejected(client, mk):
    k = mk.wallet("Old")
    client.post(f"{API}/wallets/{k['id']}/archive")
    assert upload(client, kaspi_bytes(), "k.csv", k["id"]).status_code == 422
