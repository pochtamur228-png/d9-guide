"""ORM-модели FINTRACK. Суммы — BIGINT в тиынах (*_minor). Пользователь один — user_id нет.

Структура должна совпадать с миграцией alembic/versions/0001_initial.py
(проверяется тестом test_migrations_match_models).
"""
import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


WALLET_TYPES = ("card", "cash", "savings", "other")
CATEGORY_KINDS = ("income", "expense")
TX_KINDS = ("income", "expense", "transfer", "adjustment")
TX_STATUSES = ("posted", "voided")
TX_SOURCES = ("manual", "bot", "import", "legacy", "banking")
AUDIT_ACTIONS = ("create", "update", "void", "restore")
AUDIT_ACTORS = ("app", "bot", "import", "legacy", "system")
THEMES = ("dark", "light", "system")
GOAL_STATUSES = ("active", "achieved", "archived")
NOTIF_STATUSES = ("pending", "sent", "failed", "skipped")
IMPORT_FORMATS = ("csv", "xlsx", "koshelek_json", "banking")
IMPORT_STATUSES = ("preview", "committed", "cancelled")
IMPORT_DECISIONS = ("import", "skip")
PENDING_STATUSES = ("pending", "confirmed", "cancelled", "expired")
BANK_STATUSES = ("not_configured", "pending", "active", "error", "revoked")
SYNC_STATUSES = ("running", "success", "partial", "failed")

TS = DateTime(timezone=True)


class OwnerSettings(Base):
    __tablename__ = "owner_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_owner_settings_singleton"),
        CheckConstraint(_in("theme", THEMES), name="ck_owner_settings_theme"),
        CheckConstraint("large_expense_threshold_minor > 0", name="ck_owner_settings_threshold"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    theme: Mapped[str] = mapped_column(String(10), default="system", server_default="system")
    base_currency: Mapped[str] = mapped_column(String(3), default="KZT", server_default="KZT")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Almaty", server_default="Asia/Almaty")
    notify_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    notify_daily: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    notify_weekly: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    notify_monthly: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    notify_budget: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    notify_goals: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    notify_large_expense: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    large_expense_threshold_minor: Mapped[int] = mapped_column(
        BigInteger, default=5_000_000, server_default=text("5000000")
    )
    daily_summary_time: Mapped[time] = mapped_column(Time, default=time(21, 0), server_default=text("'21:00'"))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class Wallet(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint(_in("type", WALLET_TYPES), name="ck_wallets_type"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_wallets_currency"),
        CheckConstraint("char_length(btrim(name)) > 0", name="ck_wallets_name"),
        CheckConstraint("is_active OR archived_at IS NOT NULL", name="ck_wallets_archived"),
        Index("uq_wallets_active_name", text("lower(name)"), unique=True, postgresql_where=text("is_active")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    type: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(3), default="KZT", server_default="KZT")
    opening_balance_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    current_balance_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, server_default=text("'{}'"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    archived_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint(_in("kind", CATEGORY_KINDS), name="ck_categories_kind"),
        CheckConstraint("char_length(btrim(name)) > 0", name="ck_categories_name"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(10))
    icon: Mapped[str] = mapped_column(String(8), default="", server_default="")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(Integer, default=100, server_default=text("100"))


class ImportBatch(Base):
    __tablename__ = "import_batches"
    __table_args__ = (
        CheckConstraint(_in("source_format", IMPORT_FORMATS), name="ck_import_batches_format"),
        CheckConstraint(_in("status", IMPORT_STATUSES), name="ck_import_batches_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    wallet_id: Mapped[int | None] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    source_format: Mapped[str] = mapped_column(String(20))
    mapping: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(10), default="preview", server_default="preview")
    total_rows: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    imported_rows: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_rows: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    committed_at: Mapped[datetime | None] = mapped_column(TS)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(_in("kind", TX_KINDS), name="ck_transactions_kind"),
        CheckConstraint(_in("status", TX_STATUSES), name="ck_transactions_status"),
        CheckConstraint(_in("source", TX_SOURCES), name="ck_transactions_source"),
        CheckConstraint(
            "(kind IN ('income', 'expense')) = (category_id IS NOT NULL)", name="ck_transactions_category"
        ),
        CheckConstraint("(status = 'voided') = (voided_at IS NOT NULL)", name="ck_transactions_voided"),
        CheckConstraint("version >= 1", name="ck_transactions_version"),
        UniqueConstraint("source", "external_id", name="uq_transactions_source_external"),
        Index("ix_transactions_status_occurred", "status", "occurred_at"),
        Index("ix_transactions_category_occurred", "category_id", "occurred_at"),
        Index("ix_transactions_fingerprint", "fingerprint"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="posted", server_default="posted")
    occurred_at: Mapped[datetime] = mapped_column(TS)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    description: Mapped[str] = mapped_column(String(500), default="", server_default="")
    source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"))
    external_id: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())
    voided_at: Mapped[datetime | None] = mapped_column(TS)

    entries: Mapped[list["TransactionEntry"]] = relationship(
        back_populates="transaction", cascade="all, delete-orphan", order_by="TransactionEntry.id"
    )
    category: Mapped[Category | None] = relationship()


class TransactionEntry(Base):
    __tablename__ = "transaction_entries"
    __table_args__ = (
        CheckConstraint("amount_minor <> 0", name="ck_entries_nonzero"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_entries_currency"),
        Index("ix_entries_wallet", "wallet_id"),
        Index("ix_entries_transaction", "transaction_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    wallet_id: Mapped[int] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))

    transaction: Mapped[Transaction] = relationship(back_populates="entries")
    wallet: Mapped[Wallet] = relationship()


class TransactionAuditLog(Base):
    __tablename__ = "transaction_audit_log"
    __table_args__ = (
        CheckConstraint(_in("action", AUDIT_ACTIONS), name="ck_audit_action"),
        CheckConstraint(_in("actor", AUDIT_ACTORS), name="ck_audit_actor"),
        Index("ix_audit_transaction", "transaction_id", "id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(10))
    actor: Mapped[str] = mapped_column(String(10))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Reconciliation(Base):
    __tablename__ = "reconciliations"
    __table_args__ = (
        CheckConstraint("difference_minor = actual_minor - calculated_minor", name="ck_reconciliations_diff"),
        Index("ix_reconciliations_wallet", "wallet_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wallet_id: Mapped[int] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    calculated_minor: Mapped[int] = mapped_column(BigInteger)
    actual_minor: Mapped[int] = mapped_column(BigInteger)
    difference_minor: Mapped[int] = mapped_column(BigInteger)
    adjustment_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint("limit_minor > 0", name="ck_budgets_limit"),
        CheckConstraint("extract(day from month) = 1", name="ck_budgets_month_start"),
        UniqueConstraint("month", "category_id", name="uq_budgets_month_category"),
        Index("uq_budgets_month_total", "month", unique=True, postgresql_where=text("category_id IS NULL")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[date] = mapped_column(Date)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="KZT", server_default="KZT")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class FinancialGoal(Base):
    __tablename__ = "financial_goals"
    __table_args__ = (
        CheckConstraint("target_minor > 0", name="ck_goals_target"),
        CheckConstraint(_in("status", GOAL_STATUSES), name="ck_goals_status"),
        CheckConstraint("char_length(btrim(name)) > 0", name="ck_goals_name"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    target_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="KZT", server_default="KZT")
    target_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class GoalContribution(Base):
    __tablename__ = "goal_contributions"
    __table_args__ = (
        CheckConstraint("amount_minor <> 0", name="ck_goal_contrib_nonzero"),
        Index("ix_goal_contrib_goal", "goal_id"),
        Index("ix_goal_contrib_wallet", "wallet_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("financial_goals.id", ondelete="CASCADE"))
    wallet_id: Mapped[int] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str] = mapped_column(String(200), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(_in("status", NOTIF_STATUSES), name="ck_notifications_status"),
        UniqueConstraint("kind", "period_key", name="uq_notifications_kind_period"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    period_key: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    scheduled_for: Mapped[datetime | None] = mapped_column(TS)
    sent_at: Mapped[datetime | None] = mapped_column(TS)
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class ImportRow(Base):
    __tablename__ = "import_rows"
    __table_args__ = (
        CheckConstraint(_in("decision", IMPORT_DECISIONS), name="ck_import_rows_decision"),
        CheckConstraint("kind IS NULL OR kind IN ('income', 'expense', 'transfer')", name="ck_import_rows_kind"),
        UniqueConstraint("batch_id", "row_no", name="uq_import_rows_batch_row"),
        Index("ix_import_rows_external_key", "external_key"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"))
    row_no: Mapped[int] = mapped_column(Integer)
    raw: Mapped[dict] = mapped_column(JSONB)
    occurred_at: Mapped[datetime | None] = mapped_column(TS)
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(String(500), default="", server_default="")
    kind: Mapped[str | None] = mapped_column(String(10))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id", ondelete="RESTRICT"))
    decision: Mapped[str] = mapped_column(String(10), default="import", server_default="import")
    error: Mapped[str | None] = mapped_column(String(300))
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id", ondelete="RESTRICT"))
    # Фаза 5
    to_wallet_id: Mapped[int | None] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    category_auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    duplicate_reason: Mapped[str | None] = mapped_column(String(200))
    external_key: Mapped[str | None] = mapped_column(String(80))


class BotPendingAction(Base):
    __tablename__ = "bot_pending_actions"
    __table_args__ = (CheckConstraint(_in("status", PENDING_STATUSES), name="ck_bot_pending_status"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    transaction_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), default=list, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(TS)


class BankingConnection(Base):
    __tablename__ = "banking_connections"
    __table_args__ = (CheckConstraint(_in("status", BANK_STATUSES), name="ck_banking_conn_status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(80))
    wallet_id: Mapped[int | None] = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default="not_configured", server_default="not_configured")
    external_account_ref: Mapped[str | None] = mapped_column(String(200))
    consent_expires_at: Mapped[datetime | None] = mapped_column(TS)
    token_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    last_sync_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class BankingSyncLog(Base):
    __tablename__ = "banking_sync_logs"
    __table_args__ = (
        CheckConstraint(_in("status", SYNC_STATUSES), name="ck_banking_sync_status"),
        Index("ix_banking_sync_connection", "connection_id", "started_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    connection_id: Mapped[int] = mapped_column(ForeignKey("banking_connections.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(10), default="running", server_default="running")
    fetched: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    imported: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    duplicates: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(String(500))
