# Internal IT Helpdesk & Onboarding Automator

An internal IT service portal that automates employee onboarding, SLA-tracked support ticketing, and role-based access provisioning with an immutable audit log. Built as a FastAPI + SQLAlchemy 2.0 modular monolith with APScheduler background SLA enforcement and a zero-build Tailwind + Vanilla JS frontend.

## Architecture

```mermaid
flowchart LR
  UI["Browser UI (Vanilla JS + Tailwind)"] --> API["FastAPI App (Static + /api/v1)"]
  API --> RBAC["JWT Auth & RBAC"]
  RBAC --> Tickets["Tickets & SLA Service"]
  RBAC --> Onboard["Atomic Onboarding Service"]
  RBAC --> Audit["Append-Only Audit Logs"]
  Scheduler["APScheduler (5m SLA Check)"] --> Tickets
  Onboard --> Webhooks["Webhook Ring Buffer"]
  Tickets --> DB[("PostgreSQL 16 / SQLite")]
  Onboard --> DB
  Audit --> DB
```

## Quick Start (Docker)

```bash
docker compose up --build
```

Open `http://localhost:8000` in your browser once the services are healthy.

## Demo Credentials

| Role | Email | Password |
| :--- | :--- | :--- |
| Admin | `admin@company.local` | `Admin123!` |
| IT Agent | `agent@company.local` | `Agent123!` |
| Employee | `employee@company.local` | `Employee123!` |
