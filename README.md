# Transaction Processing and Reconciliation API

A synchronous FastAPI service that records credit and debit transactions, retrieves them with filters and pagination, and produces a currency-by-currency reconciliation summary from PostgreSQL.

## Architecture

```mermaid
flowchart LR
    Client["API client / Swagger UI"] --> API["FastAPI routes"]
    API --> Validation["Pydantic request and response models"]
    API --> Logic["Transaction and reconciliation queries"]
    Logic --> Session["SQLAlchemy session / psycopg"]
    Session --> DB[("PostgreSQL")]
```

Python 3.11+, FastAPI, Pydantic, SQLAlchemy 2.x, psycopg 3, PostgreSQL 16, python-dotenv, Docker Compose, pytest, and FastAPI TestClient.

## Run locally

With Docker and the Compose plugin installed, run from the project directory.

```sh
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8000/reconciliation
```

Swagger UI is at [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). The OpenAPI JSON is at [127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json). Use `docker compose logs api db` to inspect startup and `docker compose down` to stop the services while retaining data.

To run the API in a local Python environment with PostgreSQL in Docker:

```sh
docker compose up -d --wait db
cp -n .env.example .env
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

If you already started the API container, stop it with `docker compose stop api` before starting Uvicorn on port 8000. For an existing PostgreSQL 16 instance, create two empty databases, set `DATABASE_URL` and `TEST_DATABASE_URL` in `.env` using the `postgresql+psycopg://` scheme, and apply [sql/schema.sql](sql/schema.sql) to the application database with `psql -v ON_ERROR_STOP=1 -f sql/schema.sql` using your PostgreSQL connection settings. The integration tests initialize their own schemas.

The Compose database initializes the application table and creates `transactions_test` on a fresh volume. The example credentials are for local development. If port 5432 is occupied, set `POSTGRES_PORT` and the ports in both host-side database URLs to the proposed port.

## API

| Endpoint | Behavior |
| --- | --- |
| `POST /transactions` | Creates a `POSTED` transaction and returns it with HTTP 201. A repeated reference returns 409. |
| `GET /transactions` | Returns a JSON array ordered by newest timestamp, then UUID descending. Accepts `status`, `customer_id`, `limit` (1–100, default 20), and `offset` (default 0). |
| `GET /transactions/{transaction_id}` | Looks up a UUID and returns 404 when the record is missing. |
| `GET /reconciliation` | Returns the overall count, counts by status, and counts, credits, debits, and net amount per currency. |

Request validation errors return 422. Database connectivity failures return 503, and unexpected database errors return 500 with a generic response. Error logs carry event metadata without SQL parameters or credentials.

```sh
curl -sS -X POST http://127.0.0.1:8000/transactions \
  -H 'Content-Type: application/json' \
  -d '{"transaction_reference":"sale-001","customer_id":"customer-42","amount":"19.95","currency":"USD","transaction_type":"CREDIT"}'

curl -fsS 'http://127.0.0.1:8000/transactions?customer_id=customer-42&status=POSTED&limit=10&offset=0'
curl -fsS http://127.0.0.1:8000/transactions/47e65a2a-67e6-4236-a002-5ea9c32e1a80
curl -fsS http://127.0.0.1:8000/reconciliation
```

Use the UUID returned by your POST for the individual lookup. An example creation response:

```json
{
  "transaction_reference": "sale-001",
  "customer_id": "customer-42",
  "amount": "19.95",
  "currency": "USD",
  "transaction_type": "CREDIT",
  "id": "47e65a2a-67e6-4236-a002-5ea9c32e1a80",
  "status": "POSTED",
  "created_at": "2026-11-23T08:00:00Z",
  "updated_at": "2026-11-23T08:00:00Z"
}
```

With the USD credit above, an additional USD debit of `4.95`, and an INR debit of `200.00`, reconciliation returns:

```json
{
  "total_transaction_count": 3,
  "counts_by_status": {"POSTED": 3, "PENDING": 0, "FAILED": 0},
  "currency_totals": [
    {"currency": "INR", "transaction_count": 1, "total_credit": "0.00", "total_debit": "200.00", "net_amount": "-200.00"},
    {"currency": "USD", "transaction_count": 2, "total_credit": "19.95", "total_debit": "4.95", "net_amount": "15.00"}
  ]
}
```

Send money as a JSON string for exact decimal input, especially from clients that use binary floating-point numbers. Responses serialize monetary values as decimal strings. Amounts are positive for both transaction types. Net is credits minus debits within each currency. The report covers every stored status, and an empty table produces zero counts and an empty currency list.

## PostgreSQL design

[sql/schema.sql](sql/schema.sql) defines the database-generated UUID, unique transaction reference, opaque customer identifier, fixed-scale `NUMERIC(18, 2)` amount, three-letter uppercase currency, constrained type and status, and timezone-aware creation and update timestamps. Both timestamps default to the insert transaction timestamp. The API is append-only.

- The primary key B-tree supports UUID lookups. The unique reference B-tree enforces duplicate prevention even during concurrent inserts.
- `ix_transactions_created` supports ordered retrieval across customers and statuses. UUID provides a tie-breaker when timestamps match.
- `ix_transactions_customer_created` puts the customer equality filter first, followed by the sort keys for customer history.
- `ix_transactions_status_created` follows the same pattern for status-filtered lists. With low status selectivity, PostgreSQL may choose a sequential scan. The indexes carry write and storage costs, so check actual plans and workload with `EXPLAIN (ANALYZE, BUFFERS)`.

A POST flushes a single insert to obtain generated fields and commits before responding. A database error rolls back the session. PostgreSQL SQLSTATE `23505` on the named reference constraint maps to 409. Reconciliation uses one SQL statement with `COUNT`, filtered `SUM`, `GROUP BY`, and `GROUPING SETS`, so counts and amounts are computed from the same statement snapshot.

## Run the integration tests

With the local virtual environment active and PostgreSQL running:

```sh
docker compose up -d --wait db
python -m pytest -q
```

The configured test connection needs permission to create schemas. Each test creates a uniquely named schema in the dedicated test database, applies the real DDL, and drops that schema on teardown. Tests cover creation, validation, retrieval, filtering, pagination, reconciliation, concurrent duplicates, and reuse of a session after an integrity failure.

## Enterprise backend skills demonstrated

The project applies database-enforced invariants to concurrent writes, preserves exact monetary values, pushes set-based operations into PostgreSQL, and verifies API behavior against the real database. Its separation of HTTP validation, query logic, and schema keeps each layer independently reviewable. Structured failure metadata helps diagnose errors without exposing sensitive connection details.

## Scope and future improvements

Reconciliation is an internal transaction summary. External statement matching, currency conversion, account balances, status transitions, and authentication are outside this project’s scope. All currencies share a two-decimal scale, and currency validation checks format. For larger workloads, consider cursor pagination, time-bounded reconciliation, and query-plan measurement. A deployed service would also benefit from versioned migrations, managed secrets, and an explicit policy for which transaction statuses qualify for settlement.
