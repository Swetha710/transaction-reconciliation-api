from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Numeric, String, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class TransactionType(StrEnum):
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"


class TransactionStatus(StrEnum):
    POSTED = "POSTED"
    PENDING = "PENDING"
    FAILED = "FAILED"


class Base(DeclarativeBase):
    pass


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("transaction_reference", name="uq_transactions_reference"),
        CheckConstraint("amount > 0 AND amount <> 'NaN'", name="ck_transactions_amount"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_transactions_currency"),
        CheckConstraint("transaction_type IN ('CREDIT', 'DEBIT')", name="ck_transactions_type"),
        CheckConstraint("status IN ('POSTED', 'PENDING', 'FAILED')", name="ck_transactions_status"),
        Index("ix_transactions_created", text("created_at DESC"), text("id DESC")),
        Index("ix_transactions_customer_created", "customer_id", text("created_at DESC"), text("id DESC")),
        Index("ix_transactions_status_created", "status", text("created_at DESC"), text("id DESC")),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))
    transaction_reference: Mapped[str] = mapped_column(String(128))
    customer_id: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    transaction_type: Mapped[str] = mapped_column(String(6))
    status: Mapped[str] = mapped_column(String(7), server_default=text("'POSTED'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
