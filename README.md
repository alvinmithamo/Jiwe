# Jiwe

## Backend local setup

Requirements: Python 3.12 and Docker with the Compose plugin.

1. Copy `backend/.env.example` to `backend/.env`.
2. From the repository root, start the local PostgreSQL database:

   ```powershell
   docker compose --env-file backend/.env up -d db
   ```

3. Install backend dependencies and apply migrations:

   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe manage.py migrate
   .\.venv\Scripts\python.exe manage.py runserver
   ```

The local database listens on `127.0.0.1:54329`. The example database password is
for local development only. Do not reuse it outside this machine or commit your
`backend/.env` file. SQLite remains available by omitting `DATABASE_URL`, but use
PostgreSQL for backend development and concurrency-sensitive behavior.

The backend GitHub Actions workflow runs Django checks, migration checks, and
the test suite against PostgreSQL.

Monetary fields store whole units of the listed currency: for KES, `20` means
KSh 20. Sale ledger allocations sum to the order amount; refunds are recorded as
negative reversals rather than edits to existing entries.

Authenticated customers can create an order with `POST /api/orders/`, start a
payment with `POST /api/orders/<order-reference>/payments/`, poll its state with
`GET /api/orders/<order-reference>/`, and retrieve a confirmed access token from
`GET /api/orders/<order-reference>/access-link/`. Send an `Idempotency-Key`
header for both order creation and payment initiation. The payment webhook
endpoint is `POST /api/payments/webhook/`; a configured provider adapter must
verify its signature and query authoritative payment status before settlement.
No payment adapter is enabled by default; initiation returns `503` until an
aggregator is selected and configured.

Before enabling payment initiation, set `ACCESS_LINK_ENCRYPTION_KEY` to a
generated Fernet key. For local setup, generate one with:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the key private and stable: changing it prevents decrypting access links
already issued.
