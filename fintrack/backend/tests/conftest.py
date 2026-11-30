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
