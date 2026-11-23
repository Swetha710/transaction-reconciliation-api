import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from app.config import DATABASE_URL
from app.database import get_session
from app.main import app
from app.models import Transaction

SCHEMA_SQL = (Path(__file__).resolve().parents[1] / "sql" / "schema.sql").read_text()


@pytest.fixture
def db_engine() -> Iterator[Engine]:
    test_url = make_url(os.getenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://transactions:transactions@localhost:5432/transactions_test",
    ))
    if test_url.drivername != "postgresql+psycopg":
        pytest.fail("TEST_DATABASE_URL must use postgresql+psycopg")
    if not test_url.database or test_url.database == make_url(DATABASE_URL).database:
        pytest.fail("TEST_DATABASE_URL must name a dedicated PostgreSQL test database")

    schema = f"test_{uuid4().hex}"
    admin_engine = create_engine(test_url)
    engine = create_engine(test_url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        with engine.begin() as connection:
            driver_connection = connection.connection.driver_connection
            with driver_connection.cursor() as cursor:
                cursor.execute(SCHEMA_SQL)
        yield engine
    finally:
        engine.dispose()
        try:
            with admin_engine.begin() as connection:
                connection.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        finally:
            admin_engine.dispose()


@pytest.fixture
def client(db_engine: Engine) -> Iterator[TestClient]:
    def test_session() -> Iterator[Session]:
        with Session(db_engine) as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)


def payload(reference: str = "ref-001", **overrides: str) -> dict[str, str]:
    return {
        "transaction_reference": reference,
        "customer_id": "customer-1",
        "amount": "19.95",
        "currency": "USD",
        "transaction_type": "CREDIT",
        **overrides,
    }


def post_transaction(client: TestClient, reference: str = "ref-001", **overrides: str) -> dict:
    response = client.post("/transactions", json=payload(reference, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


def test_create_transaction(client: TestClient, db_engine: Engine) -> None:
    transaction = post_transaction(client)
    assert transaction | {"id": None, "created_at": None, "updated_at": None} == (
        payload() | {"id": None, "created_at": None, "updated_at": None, "status": "POSTED"}
    )
    assert datetime.fromisoformat(transaction["created_at"]).utcoffset() is not None
    assert transaction["updated_at"] == transaction["created_at"]
    with Session(db_engine) as session:
        assert str(session.scalar(select(Transaction.id))) == transaction["id"]


def test_duplicate_transaction(client: TestClient) -> None:
    original = post_transaction(client)
    response = client.post("/transactions", json=payload(amount="1.00"))
    assert response.status_code == 409
    assert response.json() == {"detail": "Transaction reference already exists"}
    assert client.get("/transactions").json() == [original]


def test_concurrent_duplicate_transactions(client: TestClient) -> None:
    barrier = Barrier(2, timeout=5)

    def submit() -> int:
        barrier.wait()
        return client.post("/transactions", json=payload()).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _: submit(), range(2)))

    assert sorted(statuses) == [201, 409]
    assert len(client.get("/transactions").json()) == 1


@pytest.mark.parametrize("amount", ["0", "-1.23", "0.001", "NaN", "10000000000000000"])
def test_invalid_amount(client: TestClient, amount: str) -> None:
    response = client.post("/transactions", json=payload(amount=amount))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "amount"]
    assert client.get("/transactions").json() == []


def test_fetch_transactions(client: TestClient) -> None:
    first = post_transaction(client, "first")
    second = post_transaction(client, "second")
    response = client.get(f'/transactions/{first["id"]}')
    assert response.status_code == 200
    assert response.json() == first
    assert client.get("/transactions").json() == [second, first]


def test_missing_transaction(client: TestClient) -> None:
    assert client.get(f"/transactions/{uuid4()}").status_code == 404
    assert client.get("/transactions/invalid-id").status_code == 422


def test_filter_and_paginate(client: TestClient, db_engine: Engine) -> None:
    first = post_transaction(client, "first")
    post_transaction(client, "other-customer", customer_id="customer-2")
    post_transaction(client, "pending")
    newest = post_transaction(client, "newest")
    with Session(db_engine) as session:
        pending = session.scalar(select(Transaction).filter_by(transaction_reference="pending"))
        pending.status = "PENDING"
        session.commit()

    filters = {"customer_id": "customer-1", "status": "POSTED"}
    assert client.get("/transactions", params=filters).json() == [newest, first]
    assert client.get("/transactions", params=filters | {"limit": 1, "offset": 1}).json() == [first]
    assert client.get("/transactions", params={"status": "PENDING"}).json()[0]["status"] == "PENDING"
    assert client.get("/transactions", params={"limit": 0}).status_code == 422


def test_reconciliation(client: TestClient, db_engine: Engine) -> None:
    post_transaction(client, "credit-a", amount="0.10")
    post_transaction(client, "credit-b", amount="0.20")
    post_transaction(client, "debit", amount="0.05", transaction_type="DEBIT")
    with Session(db_engine) as session:
        debit = session.scalar(select(Transaction).filter_by(transaction_reference="debit"))
        debit.status = "FAILED"
        session.commit()

    assert client.get("/reconciliation").json() == {
        "total_transaction_count": 3,
        "counts_by_status": {"POSTED": 2, "PENDING": 0, "FAILED": 1},
        "currency_totals": [{
            "currency": "USD",
            "transaction_count": 3,
            "total_credit": "0.30",
            "total_debit": "0.05",
            "net_amount": "0.25",
        }],
    }


def test_multiple_currencies(client: TestClient) -> None:
    post_transaction(client, "usd", amount="20.00")
    post_transaction(client, "inr", amount="50.00", currency="INR", transaction_type="DEBIT")
    response = client.get("/reconciliation")
    assert response.status_code == 200
    report = response.json()
    assert report["total_transaction_count"] == 2
    assert report["currency_totals"] == [
        {"currency": "INR", "transaction_count": 1, "total_credit": "0.00",
         "total_debit": "50.00", "net_amount": "-50.00"},
        {"currency": "USD", "transaction_count": 1, "total_credit": "20.00",
         "total_debit": "0.00", "net_amount": "20.00"},
    ]


def test_empty_reconciliation(client: TestClient) -> None:
    assert client.get("/reconciliation").json() == {
        "total_transaction_count": 0,
        "counts_by_status": {"POSTED": 0, "PENDING": 0, "FAILED": 0},
        "currency_totals": [],
    }


def test_rollback_after_duplicate(client: TestClient, db_engine: Engine) -> None:
    with Session(db_engine) as session:
        def reuse_session() -> Session:
            return session

        app.dependency_overrides[get_session] = reuse_session
        original = post_transaction(client)
        assert client.post("/transactions", json=payload()).status_code == 409
        assert not session.in_transaction()
        assert session.is_active
        subsequent = post_transaction(client, "after-rollback")
        assert client.get("/transactions").json() == [subsequent, original]
