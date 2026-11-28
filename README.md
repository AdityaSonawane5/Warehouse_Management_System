# Warehouse Management System — API (`wms-api`)

Django REST Framework backend for the 5×5 Shuttle Warehouse Management System.

## Supported Runtime

- **Python**: `3.11+` (developed and verified on Python 3.11)
- **Database**: SQLite for local development/evaluation (honouring `SQLITE_PATH`), PostgreSQL (`DATABASE_URL`) for hosted deployment.

## Local Setup

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run database migrations:
   ```bash
   python manage.py migrate --noinput
   ```
4. Configure local evaluation / demo credentials in your shell or `.env` (see `.env.example`; never commit real passwords):
   - `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD`
   - `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD`
   - `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD`
5. Seed demo accounts, 5×5 warehouse locations, shuttle state, synthetic pallets, and 7-day occupancy history:
   ```bash
   python manage.py seed_demo
   ```
   `seed_demo` is idempotent: re-running it updates demo accounts without duplicating them and preserves existing non-demo accounts and user-created pallets.
6. Start the development server:
   ```bash
   python manage.py runserver 127.0.0.1:8000 --noreload
   ```

## Environment Variables

| Variable | Description | Default |
|---|---|---|
| `SQLITE_PATH` | Path to SQLite database file when `DATABASE_URL` is unset | `./db.sqlite3` |
| `DATABASE_URL` | PostgreSQL connection URL for hosted deployment | unset |
| `DJANGO_SECRET_KEY` | Django cryptographic secret key | dev fallback |
| `DJANGO_DEBUG` | Enable debug mode (`True`/`False`) | `False` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed hostnames | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated allowed frontend origins | `http://127.0.0.1:5173,http://localhost:5173` |
| `EVAL_*_USERNAME` / `EVAL_*_PASSWORD` | Required credentials for `seed_demo` | unset |

## Key Endpoints

- `GET /health/` — Unauthenticated readiness check (`{"status": "ok", "database": "ok"}`)
- `POST /api/auth/login/` — Obtain JWT access/refresh tokens + user profile
- `POST /api/auth/refresh/` — Refresh access token
- `GET /api/auth/me/` — Current authenticated user
- `GET /api/warehouse/floor/` — 5×5 grid state, pallet details, occupancy summary
- `POST /api/warehouse/load/` — Palletize at `A1` and transfer to a free storage location (Technician/Admin)
- `POST /api/warehouse/unload/` — Return pallet to `A1` and remove from stock (Technician/Admin)
- `GET /api/shuttle/` — DB-backed shuttle identifier, status, and battery percentage
- `GET /api/audit/dashboard/` — Current counts, 7-day occupancy history, active pallets, movement log (Auditor/Admin)
- `GET, POST /api/users/` — List/create users (Admin)
- `PATCH, DELETE /api/users/<id>/` — Update role/active state or remove user access (Admin)
- `POST /api/users/<id>/reset-password/` — Reset password and invalidate active sessions (Admin)

## Running Backend Tests

```bash
python manage.py test
```
