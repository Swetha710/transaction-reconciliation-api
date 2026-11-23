CREATE TABLE transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_reference VARCHAR(128) NOT NULL,
    customer_id VARCHAR(128) NOT NULL,
    amount NUMERIC(18, 2) NOT NULL,
    currency VARCHAR(3) NOT NULL,
    transaction_type VARCHAR(6) NOT NULL,
    status VARCHAR(7) NOT NULL DEFAULT 'POSTED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_transactions_reference UNIQUE (transaction_reference),
    CONSTRAINT ck_transactions_amount CHECK (amount > 0 AND amount <> 'NaN'),
    CONSTRAINT ck_transactions_currency CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_transactions_type CHECK (transaction_type IN ('CREDIT', 'DEBIT')),
    CONSTRAINT ck_transactions_status CHECK (status IN ('POSTED', 'PENDING', 'FAILED'))
);

CREATE INDEX ix_transactions_created ON transactions (created_at DESC, id DESC);
CREATE INDEX ix_transactions_customer_created ON transactions (customer_id, created_at DESC, id DESC);
CREATE INDEX ix_transactions_status_created ON transactions (status, created_at DESC, id DESC);
