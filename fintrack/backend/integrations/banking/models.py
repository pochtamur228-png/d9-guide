"""Общие модели банковского слоя. Суммы — целые тиыны со знаком: + поступление, − списание."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

Availability = Literal["available", "no_official_access", "planned"]
ConnectionState = Literal["not_configured", "pending", "active", "error", "revoked"]

CAPABILITIES = ("connection_status", "accounts", "transactions", "revocation")


@dataclass(frozen=True)
class ProviderInfo:
    code: str
    name: str
    country: str
    availability: Availability
    note: str
    capabilities: tuple[str, ...] = ()
    docs_url: str | None = None


@dataclass(frozen=True)
class BankAccount:
    """Счёт в банке. Только то, что нужно для сопоставления с кошельком: без номеров карт."""
    external_ref: str
    name: str
    currency: str


@dataclass(frozen=True)
class NormalizedTransaction:
    occurred_at: datetime  # с часовым поясом
    amount_minor: int  # + поступление, − списание
    currency: str
    description: str = ""
    external_id: str | None = None  # id операции в банке, если банк его даёт
    counterparty: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware")
        if self.amount_minor == 0:
            raise ValueError("amount must be non-zero")


@dataclass
class SyncResult:
    fetched: int = 0
    imported: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)


class BankingError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class NotSupported(BankingError):
    pass
