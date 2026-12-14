# Project: Internal IT Helpdesk & Onboarding Automator
## Stack
- Backend: Python 3.11+, FastAPI, SQLAlchemy 2.0 (sync), Pydantic v2, SQLite (dev) / PostgreSQL (prod via DATABASE_URL)
- Auth: PyJWT + bcrypt (passlib/bcrypt), RBAC via FastAPI Depends
- Scheduler: APScheduler (BackgroundScheduler)
- Frontend: Vanilla HTML5 + JS + Tailwind CSS (CDN) — zero Node build step
- Tests: pytest + FastAPI TestClient

## Hard Rules (Token & Quality)
1. Modular monolith layout under `backend/app/` (`core/`, `db/`, `schemas/`, `routers/`, `services/`).
2. No boilerplate prose, no obvious comments, no unused imports, no speculative abstractions.
3. Every route must enforce RBAC via `require_role([...])`.
4. `audit_logs` is strictly append-only (no PUT/PATCH/DELETE).
5. After editing, run `pytest -q` and fix any failures before finishing. Output only: files touched + test pass count.
