from datetime import date
from decimal import Decimal

import pytest

from app.bot.parser import CategoryRef, WalletRef, parse

W = [WalletRef(1, "Kaspi Gold", "card"), WalletRef(2, "Наличные", "cash"), WalletRef(3, "Копилка", "savings")]
CODES = ["salary", "freelance", "gifts", "debt_repayment", "transfer_in", "other_income", "food", "transport",
         "housing", "utilities", "healthcare", "clothing", "entertainment", "subscriptions", "shopping",
         "transfer_out", "other_expense"]
C = [CategoryRef(i + 1, c, c, "income" if i < 6 else "expense") for i, c in enumerate(CODES)]
TODAY = date(2026, 11, 30)


def one(text, wallets=W):
    r = parse(text, wallets, C, TODAY)
    assert len(r) == 1, r
    return r[0]


@pytest.mark.parametrize("text,kind,amount,cat,wallet,to_wallet", [
    # примеры из ТЗ
    ("Купил продукты на 4500 тенге с Kaspi", "expense", "4500", "food", 1, None),
    ("Получил зарплату 300000 тенге", "income", "300000", "salary", None, None),
    ("Перевёл 20000 тенге с Kaspi на наличные", "transfer", "20000", None, 1, 2),
    ("Заправил машину на 8000 наличными", "expense", "8000", "transport", 2, None),
    # ещё
    ("две тысячи пятьсот кофе картой", "expense", "2500", "food", 1, None),
    ("такси 1,5к", "expense", "1500", "transport", None, None),
    ("70 000 аванс на каспи", "income", "70000", "salary", 1, None),
    ("перекинул 10000 с наличных на копилку", "transfer", "10000", None, 2, 3),
    ("netflix 4990 с kaspi", "expense", "4990", "subscriptions", 1, None),
    ("маме 15000", "expense", "15000", "transfer_out", None, None),
    ("аптека 3200,50", "expense", "3200.50", "healthcare", None, None),
    ("+5000 вернули долг", "income", "5000", "debt_repayment", None, None),
])
def test_examples(text, kind, amount, cat, wallet, to_wallet):
    d = one(text)
    assert (d.kind, d.amount, d.category_code, d.wallet_id, d.to_wallet_id) == \
        (kind, Decimal(amount), cat, wallet, to_wallet)


def test_missing_values_are_not_invented():
    d = one("что-то 3000")
    assert d.category_id is None and d.missing() == "category"
    d = one("Получил зарплату 300000")
    assert d.wallet_id is None and d.missing() == "wallet"
    d = one("продукты")
    assert d.amount is None and d.missing() == "amount"


def test_dates():
    assert one("вчера 2000 обед").on_date == date(2026, 11, 29)
    assert one("позавчера такси 1000").on_date == date(2026, 11, 28)
    assert one("5 ноября 1000 такси").on_date == date(2026, 11, 5)
    assert one("28 декабря 1000 такси").on_date == date(2025, 12, 28)  # декабрь в ноябре — прошлый год
    assert one("1000 такси").on_date is None


def test_several_items():
    r = parse("вчера 2к обед, 1500 такси", W, C, TODAY)
    assert [(d.amount, d.category_code) for d in r] == [(Decimal(2000), "food"), (Decimal(1500), "transport")]
    assert all(d.on_date == date(2026, 11, 29) for d in r)
    r = parse("1000 такси 500 кофе", W, C, TODAY)
    assert [d.amount for d in r] == [Decimal(1000), Decimal(500)]


def test_type_words_only_when_unambiguous():
    two_cards = W + [WalletRef(4, "Halyk", "card")]
    assert one("кофе 900 картой", two_cards).wallet_id is None  # две карты — спросим
    assert one("кофе 900 с халыка", two_cards).wallet_id == 4


def test_user_category_by_name():
    cats = C + [CategoryRef(50, "user_kafe_1", "Кафе", "expense")]
    assert parse("кафешка 2500", W, cats, TODAY)[0].category_id == 50


def test_description_cleanup():
    assert one("Купил продукты на 4500 тенге с Kaspi").description == "Продукты"
    assert one("Перевёл 20000 тенге с Kaspi на наличные").description == ""
