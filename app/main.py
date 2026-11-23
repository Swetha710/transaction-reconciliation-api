import logging
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import crud
from .database import get_session
from .models import Transaction, TransactionStatus
from .schemas import Identifier, ReconciliationRead, TransactionCreate, TransactionRead

logger = logging.getLogger(__name__)
app = FastAPI(title="Transaction Processing and Reconciliation API", version="1.0.0")


def database_session(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> Iterator[Session]:
    try:
        yield session
    except SQLAlchemyError as exc:
        session.rollback()
        original = getattr(exc, "orig", None)
        sqlstate = getattr(original, "sqlstate", None)
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        if (
            isinstance(exc, IntegrityError)
            and sqlstate == "23505"
            and constraint == "uq_transactions_reference"
        ):
            logger.info("duplicate_transaction", extra={"sqlstate": sqlstate})
            raise HTTPException(409, "Transaction reference already exists") from exc

        logger.error(
            "database_operation_failed",
            extra={
                "route": request.scope["route"].path,
                "method": request.method,
                "error_type": type(exc).__name__,
                "sqlstate": sqlstate,
            },
        )
        if isinstance(exc, OperationalError):
            raise HTTPException(503, "Database temporarily unavailable") from exc
        raise HTTPException(500, "Database operation failed") from exc


DatabaseSession = Annotated[Session, Depends(database_session, scope="function")]


@app.post("/transactions", status_code=201, responses={409: {"description": "Duplicate reference"}})
def create_transaction(data: TransactionCreate, session: DatabaseSession) -> TransactionRead:
    return crud.create_transaction(session, data)


@app.get("/transactions")
def list_transactions(
    session: DatabaseSession,
    status: TransactionStatus | None = None,
    customer_id: Annotated[Identifier | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0,
) -> list[TransactionRead]:
    transactions = crud.list_transactions(session, status, customer_id, limit, offset)
    return [TransactionRead.model_validate(transaction) for transaction in transactions]


@app.get("/transactions/{transaction_id}", responses={404: {"description": "Transaction not found"}})
def get_transaction(transaction_id: UUID, session: DatabaseSession) -> TransactionRead:
    transaction = session.get(Transaction, transaction_id)
    if transaction is None:
        raise HTTPException(404, "Transaction not found")
    return TransactionRead.model_validate(transaction)


@app.get("/reconciliation")
def reconciliation(session: DatabaseSession) -> ReconciliationRead:
    return crud.reconcile(session)
