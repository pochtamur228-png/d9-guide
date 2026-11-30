"""Pydantic-схемы API. Суммы на входе — строка или целое (тенге), на выходе — строка '4500.00'."""
from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.models import Category, Transaction, Wallet
from app.money import MoneyError, from_minor, to_minor
from app.timeutil import tz


def _money(v):
    if isinstance(v, float):
        raise ValueError("Передавайте сумму строкой, например \"4500.50\"")
    try:
        return to_minor(v)
    except MoneyError as e:
        raise ValueError(str(e)) from e


Money = Annotated[int, BeforeValidator(_money)]  # значение после валидации — тиыны

WalletType = Literal["card", "cash", "savings", "other"]
Currency = Annotated[str, Field(pattern="^[A-Z]{3}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- settings

class SettingsOut(BaseModel):
    theme: str
    base_currency: str
    timezone: str
    notify_daily: bool
    notify_weekly: bool
    notify_monthly: bool
    notify_budget: bool
    notify_goals: bool
    notify_large_expense: bool
    large_expense_threshold: str
    daily_summary_time: time


class SettingsPatch(Strict):
    theme: Literal["dark", "light", "system"] | None = None
    notify_daily: bool | None = None
    notify_weekly: bool | None = None
    notify_monthly: bool | None = None
    notify_budget: bool | None = None
    notify_goals: bool | None = None
    notify_large_expense: bool | None = None
    large_expense_threshold: Money | None = None
    daily_summary_time: time | None = None

    @field_validator("large_expense_threshold")
    @classmethod
    def _pos(cls, v):
        if v is not None and v <= 0:
            raise ValueError("Порог должен быть больше нуля")
        return v


# ---------------------------------------------------------------- wallets

class WalletCreate(Strict):
    name: str = Field(min_length=1, max_length=60)
    type: WalletType
    currency: Currency = "KZT"
    opening_balance: Money = 0
    aliases: list[str] = Field(default_factory=list, max_length=20)
    sort_order: int = 0


class WalletPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    type: WalletType | None = None
    opening_balance: Money | None = None
    aliases: list[str] | None = Field(default=None, max_length=20)
    sort_order: int | None = None


class WalletOut(BaseModel):
    id: int
    name: str
    type: str
    currency: str
    opening_balance: str
    current_balance: str
    aliases: list[str]
    sort_order: int
    is_active: bool
    created_at: datetime
    archived_at: datetime | None

    @classmethod
    def of(cls, w: Wallet) -> "WalletOut":
        return cls(id=w.id, name=w.name, type=w.type, currency=w.currency,
                   opening_balance=from_minor(w.opening_balance_minor),
                   current_balance=from_minor(w.current_balance_minor), aliases=list(w.aliases or []),
                   sort_order=w.sort_order, is_active=w.is_active, created_at=w.created_at,
                   archived_at=w.archived_at)


class ReconcileIn(Strict):
    actual: Money
    confirm: bool = False
    note: str = Field(default="", max_length=200)


class ReconcileOut(BaseModel):
    wallet_id: int
    calculated: str
    actual: str
    difference: str
    confirmed: bool
    reconciliation_id: int | None
    adjustment_transaction_id: int | None
    wallet: WalletOut


class ReconciliationOut(BaseModel):
    id: int
    calculated: str
    actual: str
    difference: str
    adjustment_transaction_id: int | None
    created_at: datetime


# ---------------------------------------------------------------- categories

class CategoryOut(BaseModel):
    id: int
    code: str
    name: str
    kind: str
    icon: str
    is_system: bool
    is_archived: bool
    sort_order: int

    @classmethod
    def of(cls, c: Category) -> "CategoryOut":
        return cls(id=c.id, code=c.code, name=c.name, kind=c.kind, icon=c.icon, is_system=c.is_system,
                   is_archived=c.is_archived, sort_order=c.sort_order)


class CategoryCreate(Strict):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["income", "expense"]
    icon: str = Field(default="", max_length=8)


class CategoryPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    icon: str | None = Field(default=None, max_length=8)
    is_archived: bool | None = None
    sort_order: int | None = None


# ---------------------------------------------------------------- transactions

class TransactionIn(Strict):
    kind: Literal["income", "expense", "transfer", "adjustment"]
    amount: Money
    wallet_id: int
    to_wallet_id: int | None = None
    to_amount: Money | None = None
    category_id: int | None = None
    occurred_at: datetime | None = None
    description: str = Field(default="", max_length=500)


class TransactionUpdate(TransactionIn):
    version: int = Field(ge=1)


class EntryOut(BaseModel):
    wallet_id: int
    amount: str
    currency: str


class TransactionOut(BaseModel):
    id: int
    kind: str
    status: str
    occurred_at: datetime
    amount: str  # для income/expense/transfer — положительная, для adjustment — со знаком
    currency: str
    wallet_id: int
    to_wallet_id: int | None
    to_amount: str | None
    category_id: int | None
    description: str
    source: str
    version: int
    created_at: datetime
    updated_at: datetime
    voided_at: datetime | None
    entries: list[EntryOut]

    @classmethod
    def of(cls, t: Transaction) -> "TransactionOut":
        es = sorted(t.entries, key=lambda e: (e.amount_minor > 0, e.id or 0))
        to_wallet = to_amount = None
        if t.kind == "transfer":
            src, dst = es[0], es[-1]
            amount, currency, wallet_id = from_minor(-src.amount_minor), src.currency, src.wallet_id
            to_wallet, to_amount = dst.wallet_id, from_minor(dst.amount_minor)
        else:
            e = es[0]
            amount = from_minor(abs(e.amount_minor) if t.kind != "adjustment" else e.amount_minor)
            currency, wallet_id = e.currency, e.wallet_id
        return cls(
            id=t.id, kind=t.kind, status=t.status, occurred_at=t.occurred_at.astimezone(tz()), amount=amount, currency=currency,
            wallet_id=wallet_id, to_wallet_id=to_wallet, to_amount=to_amount, category_id=t.category_id,
            description=t.description, source=t.source, version=t.version, created_at=t.created_at,
            updated_at=t.updated_at, voided_at=t.voided_at,
            entries=[EntryOut(wallet_id=e.wallet_id, amount=from_minor(e.amount_minor), currency=e.currency)
                     for e in es],
        )


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    next_before_id: int | None


class AuditOut(BaseModel):
    id: int
    action: str
    actor: str
    before: dict | None
    after: dict | None
    created_at: datetime


# ---------------------------------------------------------------- imports

class KoshelekImportIn(Strict):
    backup: str = Field(min_length=2, max_length=5 * 1024 * 1024)
    confirm: bool = False


Period = Literal["day", "week", "month", "year"]

