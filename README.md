# Kassa Pro

A universal store point-of-sale (cash register) engine, built for a real retail shop and wired into Azerbaijan's **eKassam** fiscal cash-register API — not a tutorial project.

## Features

- **Full POS flow** — categories, products, barcode-scanned sale, receiving/stock-in.
- **Fiscal integration (eKassam)** — signed, timestamped requests to the national fiscal API so every sale is properly registered.
- **Role-based PIN login** — staff and admin roles, forced PIN change on first login, session locking, admin-approval step for sensitive actions.
- **Audit log** — every sensitive action (login, PIN change, approvals) is recorded with who/when.
- **Watchdog** — a scheduled health check restarts the service if it goes down.

## Stack

- **Backend:** Python, FastAPI, SQLite (WAL mode)
- **Frontend:** vanilla JS
- **Fiscal layer:** `ekassam.py` — HMAC-signed requests to the eKassam terminal API

## Run locally

```bash
python server.py   # -> http://localhost:8793
```

Data, logs, backups and the local product catalog dump are gitignored — this repo is source only; no business or customer data ships with it.
