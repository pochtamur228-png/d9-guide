"""Бот через настоящий вебхук: команды, ввод фразой, уточнение, подтверждение, отмена."""
import itertools

import pytest

from tests.test_analytics import API

HOOK = "/telegram/webhook/" + "p" * 40
HDR = {"X-Telegram-Bot-Api-Secret-Token": "h" * 40}
OWNER = 111
_ids = itertools.count(1)


@pytest.fixture
def bot(anon, tg):
    class B:
        def send(self, text, user=OWNER, chat_type="private"):
            upd = {"update_id": next(_ids), "message": {
                "message_id": next(_ids), "from": {"id": user}, "chat": {"id": user, "type": chat_type},
                "text": text}}
            r = anon.post(HOOK, json=upd, headers=HDR)
            assert r.status_code == 200 and r.json() == {"ok": True}

        def buttons(self):
            for m, p in reversed(tg.calls):
                kb = (p.get("reply_markup") or {}).get("inline_keyboard")
                if kb:
                    return [b for row in kb for b in row]
            return []

        def click(self, label, user=OWNER):
            btn = next(b for b in self.buttons() if label in b["text"])
            upd = {"update_id": next(_ids), "callback_query": {
                "id": str(next(_ids)), "from": {"id": user}, "data": btn["callback_data"],
                "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}}}}
            assert anon.post(HOOK, json=upd, headers=HDR).status_code == 200

        def last(self):
            return tg.texts()[-1]

    return B()


def txs(client):
    return client.get(f"{API}/transactions").json()["items"]


def test_webhook_secrets(anon):
    upd = {"update_id": 1, "message": {"from": {"id": OWNER}, "chat": {"id": OWNER, "type": "private"},
                                       "text": "/help"}}
    assert anon.post("/telegram/webhook/wrong", json=upd, headers=HDR).status_code == 404
    assert anon.post(HOOK, json=upd).status_code == 404
    assert anon.post(HOOK, json=upd, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 404


def test_stranger_rejected(bot, client, mk, tg):
    mk.wallet("Kaspi", opening="1000")
    bot.send("такси 1000", user=999)
    assert tg.texts() == ["Это личный бот. Доступ закрыт."]
    bot.send("/balance", user=999)
    assert "Kaspi" not in " ".join(tg.texts())
    assert txs(client) == []


def test_groups_ignored(bot, tg):
    bot.send("/balance", chat_type="group")
    assert tg.calls == []


def test_spec_example_expense_flow(bot, client, mk, cat, tg):
    k = mk.wallet("Kaspi Gold", opening="10000")
    mk.wallet("Наличные", type="cash")
    bot.send("Купил продукты на 4500 тенге с Kaspi")
    assert "Проверьте запись" in bot.last() and "4 500 ₸" in bot.last() and "Kaspi Gold" in bot.last()
    assert txs(client) == []  # без подтверждения ничего не записано
    bot.click("Сохранить")
    items = txs(client)
    assert len(items) == 1
    t = items[0]
    assert (t["kind"], t["amount"], t["category_id"], t["wallet_id"], t["source"]) == \
        ("expense", "4500.00", cat["food"], k["id"], "bot")
    assert "Сохранено" in bot.last() and "5 500 ₸" in bot.last()
    bot.click("Сохранить") if any("Сохранить" in b["text"] for b in bot.buttons()) else None
    assert len(txs(client)) == 1


def test_double_confirm_creates_one(bot, client, mk, tg, anon):
    mk.wallet("Kaspi", opening="10000")
    bot.send("такси 1500")
    btn = next(b for b in bot.buttons() if "Сохранить" in b["text"])
    for _ in range(3):
        upd = {"update_id": next(_ids), "callback_query": {
            "id": "x", "from": {"id": OWNER}, "data": btn["callback_data"],
            "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}}}}
        anon.post(HOOK, json=upd, headers=HDR)
    assert len(txs(client)) == 1
    assert any(p.get("text") == "Уже сохранено" for p in tg.sent("answerCallbackQuery"))


def test_repeated_update_id_processed_once(anon, client, mk, tg):
    mk.wallet("Kaspi", opening="100")
    upd = {"update_id": 777, "message": {"message_id": 5, "from": {"id": OWNER},
                                         "chat": {"id": OWNER, "type": "private"}, "text": "такси 100"}}
    anon.post(HOOK, json=upd, headers=HDR)
    anon.post(HOOK, json=upd, headers=HDR)
    assert len([t for t in tg.texts() if "Проверьте" in t]) == 1


def test_asks_wallet_when_ambiguous(bot, client, mk, cat):
    mk.wallet("Kaspi", opening="0")
    cash = mk.wallet("Наличные", type="cash")
    bot.send("Получил зарплату 300000 тенге")
    assert "На какой кошелёк" in bot.last()
    bot.click("Наличные")
    assert "Проверьте" in bot.last()
    bot.click("Сохранить")
    t = txs(client)[0]
    assert (t["kind"], t["category_id"], t["wallet_id"]) == ("income", cat["salary"], cash["id"])


def test_transfer_flow(bot, client, mk):
    k = mk.wallet("Kaspi", opening="50000")
    c = mk.wallet("Наличные", type="cash")
    bot.send("Перевёл 20000 тенге с Kaspi на наличные")
    assert "Перевод" in bot.last() and "Kaspi → Наличные" in bot.last()
    bot.click("Сохранить")
    assert (mk.balance(k["id"]), mk.balance(c["id"])) == ("30000.00", "20000.00")
    s = client.get(f"{API}/analytics/summary?period=month").json()
    assert (s["income"], s["expense"]) == ("0.00", "0.00")


def test_asks_amount_then_continues(bot, client, mk, cat):
    mk.wallet("Kaspi")
    bot.send("продукты")
    assert "Сколько" in bot.last()
    bot.send("4 500")
    assert "Проверьте" in bot.last()  # кошелёк один — выбран без вопроса
    bot.click("Сохранить")
    assert txs(client)[0]["amount"] == "4500.00"


def test_asks_category_when_unknown(bot, client, mk, cat):
    mk.wallet("Kaspi")
    bot.send("что-то 3000")
    assert "Какая категория" in bot.last()
    bot.click("Покупки")
    bot.click("Сохранить")
    assert txs(client)[0]["category_id"] == cat["shopping"]


def test_edit_category_before_saving(bot, client, mk, cat):
    mk.wallet("Kaspi")
    bot.send("такси 1000")
    bot.click("Категория")
    bot.click("Развлечения")
    bot.click("Сохранить")
    assert txs(client)[0]["category_id"] == cat["entertainment"]


def test_two_items_one_wallet_question(bot, client, mk):
    mk.wallet("Kaspi")
    c = mk.wallet("Наличные", type="cash")
    bot.send("вчера 2к обед, 1500 такси")
    assert "С какого кошелька" in bot.last()
    bot.click("Наличные")  # один ответ — для обеих записей
    assert "Проверьте 2 записи" in bot.last()
    bot.click("Сохранить")
    items = txs(client)
    assert len(items) == 2 and {t["wallet_id"] for t in items} == {c["id"]}


def test_cancel(bot, client, mk):
    mk.wallet("Kaspi")
    bot.send("такси 1000")
    bot.click("Отмена")
    assert "Не сохранено" in bot.last()
    assert txs(client) == []


def test_undo_after_save(bot, client, mk):
    k = mk.wallet("Kaspi", opening="5000")
    bot.send("такси 1000")
    bot.click("Сохранить")
    bot.click("Отменить запись")
    assert mk.balance(k["id"]) == "5000.00"
    assert client.get(f"{API}/transactions?include_voided=true").json()["items"][0]["status"] == "voided"


def test_duplicate_warning(bot, client, mk):
    mk.wallet("Kaspi", opening="5000")
    bot.send("такси 1000")
    bot.click("Сохранить")
    bot.send("такси 1000")
    assert "Похожая запись" in bot.last()


def test_no_wallets(bot, tg):
    bot.send("такси 1000")
    assert "Сначала создайте кошелёк" in bot.last()


def test_commands(bot, client, mk, cat, tg):
    k = mk.wallet("Kaspi", opening="100000")
    mk.tx(kind="expense", amount="4500", wallet_id=k["id"], category_id=cat["food"])
    bot.send("/start")
    start = tg.sent("sendMessage")[-1]
    assert start["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"] == "https://fintrack.test/"
    assert client.get(f"{API}/me").status_code == 200
    bot.send("/balance")
    assert "Kaspi: 95 500 ₸" in bot.last()
    bot.send("/report")
    assert "Расходы: 4 500 ₸" in bot.last() and "Продукты" in bot.last()
    bot.send("/report неделя")
    assert "Неделя" in bot.last()
    bot.send("/goals")
    assert "Целей пока нет" in bot.last()
    bot.send("/help")
    assert "/balance" in bot.last()
    bot.send("/add")
    assert "одной фразой" in bot.last()
    bot.send("/add такси 700")
    assert "Проверьте" in bot.last()
    bot.send("/unknown")
    assert "Не знаю такой команды" in bot.last()


def test_start_remembers_chat_for_notifications(bot):
    from sqlalchemy import select

    from app.db import get_session
    from app.models import OwnerSettings

    bot.send("/start")
    db = next(get_session())
    assert db.scalar(select(OwnerSettings.notify_chat_id)) == OWNER


def test_html_is_escaped(bot, mk, tg):
    mk.wallet("Kaspi")
    bot.send("<b>такси</b> 100 <script>")
    assert "<script>" not in bot.last()
