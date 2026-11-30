"""Банковский слой: реестр, честный отказ без доступа, конвейер синхронизации на тестовом адаптере."""
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import pytest

from app.models import BankingConnection, BankingSyncLog, Transaction
from app.timeutil import tz
from integrations.banking import registry
from integrations.banking.base_adapter import BankingAdapter
from integrations.banking.models import BankAccount, NormalizedTransaction, NotSupported, ProviderInfo
from integrations.banking.sync_service import sync_connection

API = "/api/v1"


def test_kz_providers_are_honest(client):
    r = client.get(f"{API}/banking/providers").json()
    codes = {p["code"]: p for p in r}
    assert {"kaspi", "halyk", "freedom"} <= set(codes)
    assert all(p["availability"] == "no_official_access" for p in r)
    assert "CSV" in codes["kaspi"]["note"]
    with pytest.raises(NotSupported):
        registry.get("kaspi").fetch_transactions(None, "x", datetime.now(tz()))
    assert client.get(f"{API}/banking/connections").json() == []


def test_sync_refuses_without_official_access(client, mk, db):
    w = mk.wallet("Kaspi")
    conn = BankingConnection(provider="kaspi", display_name="Kaspi", wallet_id=w["id"], status="not_configured")
    db.add(conn)
    db.commit()
    res = sync_connection(db, conn.id, datetime(2026, 11, 1, tzinfo=tz()))
    db.commit()
    assert res.imported == 0 and "Официального доступа" in res.errors[0]
    log = db.query(BankingSyncLog).one()
    assert log.status == "failed" and log.finished_at is not None


class FakeBank(BankingAdapter):
    """Тестовый «банк» — только в тестах. В продакшене не регистрируется."""
    info = ProviderInfo(code="testbank", name="Test Bank", country="XX", availability="available", note="test",
                        capabilities=("accounts", "transactions"))

    def __init__(self, raws):
        self.raws = raws

    def connection_status(self, connection: Any) -> str:
        return "active"

    def list_accounts(self, connection: Any) -> list[BankAccount]:
        return [BankAccount("acc-1", "Основной", "KZT")]

    def fetch_transactions(self, connection: Any, account_ref: str, since: datetime) -> Iterable[dict[str, Any]]:
        return [r for r in self.raws if r["at"] >= since]

    def normalize(self, raw: dict[str, Any]) -> NormalizedTransaction:
        return NormalizedTransaction(occurred_at=raw["at"], amount_minor=raw["amount"], currency="KZT",
                                     description=raw["desc"], external_id=raw["id"])

    def revoke(self, connection: Any) -> None:
        return None


@pytest.fixture
def fake_bank():
    raws = [
        {"id": "t1", "at": datetime(2026, 11, 2, 10, tzinfo=tz()), "amount": -450_000, "desc": "Magnum"},
        {"id": "t2", "at": datetime(2026, 11, 3, 10, tzinfo=tz()), "amount": 30_000_000, "desc": "Зарплата"},
    ]
    adapter = registry.register(FakeBank(raws))
    yield adapter
    registry.unregister("testbank")


def test_sync_pipeline_with_dedupe(client, mk, cat, db, fake_bank):
    w = mk.wallet("Test", opening="0")
    conn = BankingConnection(provider="testbank", display_name="Test", wallet_id=w["id"], status="active",
                             external_account_ref="acc-1")
    db.add(conn)
    db.commit()
    since = datetime(2026, 11, 1, tzinfo=tz())
    r1 = sync_connection(db, conn.id, since)
    db.commit()
    assert (r1.fetched, r1.imported, r1.duplicates, r1.errors) == (2, 2, 0, [])
    txs = db.query(Transaction).order_by(Transaction.id).all()
    assert [t.source for t in txs] == ["banking", "banking"]
    assert txs[0].category_id == cat["food"] and txs[1].category_id == cat["salary"]
    fake_bank.raws.append({"id": "t3", "at": datetime(2026, 11, 4, 10, tzinfo=tz()), "amount": -100_000, "desc": "Такси"})
    r2 = sync_connection(db, conn.id, since)
    db.commit()
    assert (r2.imported, r2.duplicates) == (1, 2)
    assert client.get(f"{API}/wallets/{w['id']}").json()["current_balance"] == "294500.00"
    assert [x.status for x in db.query(BankingSyncLog).order_by(BankingSyncLog.id)] == ["success", "success"]


def test_normalized_transaction_validation():
    with pytest.raises(ValueError):
        NormalizedTransaction(occurred_at=datetime(2026, 1, 1), amount_minor=1, currency="KZT")
    with pytest.raises(ValueError):
        NormalizedTransaction(occurred_at=datetime(2026, 1, 1, tzinfo=tz()), amount_minor=0, currency="KZT")
