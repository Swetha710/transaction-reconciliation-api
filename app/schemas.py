from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .models import TransactionStatus, TransactionType

Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00]+$")
]


class TransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_reference: Identifier
    customer_id: Identifier
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    transaction_type: TransactionType


class TransactionRead(TransactionCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: TransactionStatus
    created_at: datetime
    updated_at: datetime


class CurrencyTotals(BaseModel):
    currency: str
    transaction_count: int
    total_credit: Decimal
    total_debit: Decimal
    net_amount: Decimal


class ReconciliationRead(BaseModel):
    total_transaction_count: int
    counts_by_status: dict[TransactionStatus, int]
    currency_totals: list[CurrencyTotals]
