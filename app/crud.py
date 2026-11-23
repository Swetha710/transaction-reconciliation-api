from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import Transaction, TransactionStatus
from .schemas import CurrencyTotals, ReconciliationRead, TransactionCreate, TransactionRead


def create_transaction(session: Session, data: TransactionCreate) -> TransactionRead:
    transaction = Transaction(**data.model_dump(mode="python"))
    session.add(transaction)
    session.flush()
    response = TransactionRead.model_validate(transaction)
    session.commit()
    return response


def list_transactions(
    session: Session,
    status: TransactionStatus | None,
    customer_id: str | None,
    limit: int,
    offset: int,
) -> list[Transaction]:
    query = select(Transaction)
    if status is not None:
        query = query.where(Transaction.status == status)
    if customer_id is not None:
        query = query.where(Transaction.customer_id == customer_id)
    query = query.order_by(Transaction.created_at.desc(), Transaction.id.desc())
    return list(session.scalars(query.limit(limit).offset(offset)))


RECONCILIATION_SQL = text("""
    SELECT currency, NULL::varchar AS status, COUNT(*) AS transaction_count,
           COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'CREDIT'), 0.00)
               AS total_credit,
           COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'DEBIT'), 0.00)
               AS total_debit,
           COALESCE(SUM(CASE WHEN transaction_type = 'CREDIT' THEN amount ELSE -amount END), 0.00)
               AS net_amount
    FROM transactions
    GROUP BY currency
    UNION ALL
    SELECT NULL, status, COUNT(*), NULL, NULL, NULL
    FROM transactions
    GROUP BY GROUPING SETS ((), (status))
    ORDER BY currency NULLS FIRST, status NULLS FIRST
""")


def reconcile(session: Session) -> ReconciliationRead:
    total_count = 0
    counts_by_status = dict.fromkeys(TransactionStatus, 0)
    currency_totals = []
    for row in session.execute(RECONCILIATION_SQL).mappings():
        if row["currency"] is not None:
            currency_totals.append(CurrencyTotals.model_validate(row))
        elif row["status"] is not None:
            counts_by_status[TransactionStatus(row["status"])] = row["transaction_count"]
        else:
            total_count = row["transaction_count"]

    return ReconciliationRead(
        total_transaction_count=total_count,
        counts_by_status=counts_by_status,
        currency_totals=currency_totals,
    )
