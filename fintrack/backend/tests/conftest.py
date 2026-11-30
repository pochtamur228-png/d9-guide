import json
import os
import time

os.environ.update({
    "FINTRACK_ENV": "test",
    "FINTRACK_BOT_TOKEN": "123456:TEST-token-not-real",
    "FINTRACK_OWNER_TELEGRAM_ID": "111",
    "FINTRACK_DATABASE_URL": os.environ.get(
        "FINTRACK_TEST_DATABASE_URL", "postgresql+psycopg://fintrack:fintrack@localhost:5432/fintrack_test"),
    "FINTRACK_RATE_LIMIT_PER_MINUTE": "100000",
    "FINTRACK_WEBHOOK_PATH_SECRET": "p" * 40,
    "FINTRACK_WEBHOOK_HEADER_SECRET": "h" * 40,
    "FINTRACK_CRON_SECRET": "c" * 40,
    "FINTRACK_PUBLIC_URL": "https://fintrack.test",
})

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import get_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.security.telegram_auth import sign_init_data  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_TABLES = ("goal_contributions, financial_goals, budgets, reconciliations, import_rows, transaction_audit_log, "
               "transaction_entries, transactions, import_batches, banking_sync_logs, banking_connections, "
               "notifications, bot_pending_actions, wallets")


def init_data(user_id: int = 111, auth_date: int | None = None, token: str | None = None) -> str:
    fields = {
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps({"id": user_id, "first_name": "Владелец", "language_code": "ru"}, ensure_ascii=False),
    }
    return sign_init_data(fields, token or get_settings().bot_token)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    engine = get_engine()
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean():
    with get_engine().begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))  # выключает триггеры только для очистки
        c.execute(text(f"TRUNCATE {DATA_TABLES} RESTART IDENTITY CASCADE"))
        c.execute(text("DELETE FROM categories WHERE NOT is_system"))
        c.execute(text("UPDATE categories SET is_archived = false"))
        c.execute(text("DELETE FROM owner_settings; INSERT INTO owner_settings (id) VALUES (1)"))
    yield


class FakeTelegram:
    """Записывает вызовы Bot API вместо отправки в Telegram."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self._mid = 100

    def call(self, method, **params):
        self.calls.append((method, params))
        if method == "sendMessage":
            self._mid += 1
            return {"message_id": self._mid}
        return True

    def sent(self, method=None):
        return [p for m, p in self.calls if method is None or m == method]

    def texts(self):
        return [p.get("text", "") for m, p in self.calls if m in ("sendMessage", "editMessageText")]


@pytest.fixture(autouse=True)
def tg():
    from app.bot import handlers
    from app.bot.telegram import set_telegram

    fake = FakeTelegram()
    set_telegram(fake)
    handlers._seen_updates.clear()
    yield fake
    set_telegram(None)


@pytest.fixture
def db():
    """Сессия БД для тестов сервисов; закрывается, чтобы не держать блокировки."""
    from app.db import get_session

    gen = get_session()
    s = next(gen)
    yield s
    s.rollback()
    gen.close()


@pytest.fixture(scope="session")
def app():
    return create_app()


@pytest.fixture
def anon(app):
    return TestClient(app)


@pytest.fixture
def client(app):
    c = TestClient(app)
    c.headers["Authorization"] = "tma " + init_data()
    return c


@pytest.fixture
def cat(client):
    """code → id системных категорий."""
    return {c["code"]: c["id"] for c in client.get("/api/v1/categories").json()}


@pytest.fixture
def mk(client):
    """Хелперы для создания кошельков и операций с проверкой статуса."""
    class H:
        def wallet(self, name, type="card", opening="0", currency="KZT", **kw):
            r = client.post("/api/v1/wallets", json={"name": name, "type": type, "opening_balance": opening,
                                                     "currency": currency, **kw})
            assert r.status_code == 201, r.text
            return r.json()

        def tx(self, expect=201, headers=None, **body):
            r = client.post("/api/v1/transactions", json=body, headers=headers or {})
            assert r.status_code == expect, r.text
            return r.json()

        def balance(self, wallet_id):
            return client.get(f"/api/v1/wallets/{wallet_id}").json()["current_balance"]

    return H()
