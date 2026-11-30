"""Интерфейс адаптера банка. Каждый провайдер реализует то, что разрешает официальный API банка.

Чего адаптер НЕ делает никогда: не просит пароль от банка, SMS-коды, CVV, PIN; не входит
в интернет-банк от имени пользователя; не обходит защиту банка; не парсит чужие сессии.
Авторизация — только официальная (OAuth/согласие пользователя на стороне банка).
"""
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from integrations.banking.models import BankAccount, NormalizedTransaction, NotSupported, ProviderInfo


class BankingAdapter(ABC):
    info: ProviderInfo

    @abstractmethod
    def connection_status(self, connection: Any) -> str:
        """Состояние подключения у банка: active / revoked / error ..."""

    @abstractmethod
    def list_accounts(self, connection: Any) -> list[BankAccount]:
        """Счета, доступные по согласию."""

    @abstractmethod
    def fetch_transactions(self, connection: Any, account_ref: str, since: datetime) -> Iterable[dict[str, Any]]:
        """Сырые операции банка с даты since (включительно)."""

    @abstractmethod
    def normalize(self, raw: dict[str, Any]) -> NormalizedTransaction:
        """Сырая операция банка → общий формат FINTRACK."""

    @abstractmethod
    def revoke(self, connection: Any) -> None:
        """Отозвать доступ (у банка) — после этого токены удаляются."""


class UnavailableAdapter(BankingAdapter):
    """Провайдер, у которого нет официального доступа к личным операциям. Все вызовы — отказ."""

    def _refuse(self):
        raise NotSupported(self.info.note)

    def connection_status(self, connection: Any) -> str:
        return "not_configured"

    def list_accounts(self, connection: Any) -> list[BankAccount]:
        self._refuse()
        return []

    def fetch_transactions(self, connection: Any, account_ref: str, since: datetime) -> Iterable[dict[str, Any]]:
        self._refuse()
        return []

    def normalize(self, raw: dict[str, Any]) -> NormalizedTransaction:
        self._refuse()
        raise AssertionError

    def revoke(self, connection: Any) -> None:
        return None
