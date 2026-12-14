from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.database import Base, get_db
from app.db.models import AuditLog, Ticket, TicketPriority, User, UserEntitlement
from app.db.seed import seed_users
from app.main import app
from app.services.webhooks import clear_webhook_events, get_recent_webhook_events


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    clear_webhook_events()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    seed_users(db)
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        clear_webhook_events()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()["access_token"]


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_atomic_onboarding_creates_user_entitlements_ticket_audit_and_webhook(
    client: TestClient, db_session: Session
) -> None:
    admin_token = _login(client, "admin@company.local", "Admin123!")
    admin = db_session.scalar(select(User).where(User.email == "admin@company.local"))
    assert admin is not None

    res = client.post(
        "/api/v1/onboarding/new-hire",
        json={"first_name": "Alice", "last_name": "Smith", "department": "Engineering"},
        headers=_auth_header(admin_token),
    )
    assert res.status_code == 201
    body = res.json()

    created_user = body["user"]
    assert created_user["email"] == "alice.smith@company.local"
    assert created_user["department"] == "Engineering"
    assert created_user["role"] == "employee"
    assert len(body["temp_password"]) >= 8

    login_token = _login(client, "alice.smith@company.local", body["temp_password"])
    assert len(login_token) > 0

    entitlements = body["entitlements"]
    assert [item["resource_name"] for item in entitlements] == ["VPN", "GitHub", "Staging DB"]
    assert all(item["status"] == "pending" for item in entitlements)

    ticket = db_session.get(Ticket, body["ticket_id"])
    assert ticket is not None
    assert ticket.priority == TicketPriority.HIGH.value
    assert ticket.requester_id == admin.id

    audit_log = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "USER_ONBOARDED",
            AuditLog.target_id == str(created_user["id"]),
        )
    )
    assert audit_log is not None
    assert audit_log.actor_id == admin.id
    assert audit_log.metadata_json["ticket_id"] == ticket.id

    events = get_recent_webhook_events()
    assert len(events) == 1
    assert events[0]["event"] == "USER_ONBOARDED"
    assert events[0]["payload"]["email"] == "alice.smith@company.local"


def test_onboarding_default_department_and_duplicate_conflict(client: TestClient) -> None:
    admin_token = _login(client, "admin@company.local", "Admin123!")

    res = client.post(
        "/api/v1/onboarding/new-hire",
        json={"first_name": "Bob", "last_name": "Jones", "department": "Marketing"},
        headers=_auth_header(admin_token),
    )
    assert res.status_code == 201
    assert [item["resource_name"] for item in res.json()["entitlements"]] == ["Email", "Slack"]

    dup = client.post(
        "/api/v1/onboarding/new-hire",
        json={"first_name": "Bob", "last_name": "Jones", "department": "Marketing"},
        headers=_auth_header(admin_token),
    )
    assert dup.status_code == 409


def test_onboarding_non_admin_forbidden(client: TestClient) -> None:
    for email, password in [
        ("employee@company.local", "Employee123!"),
        ("agent@company.local", "Agent123!"),
    ]:
        token = _login(client, email, password)
        res = client.post(
            "/api/v1/onboarding/new-hire",
            json={"first_name": "Test", "last_name": "User", "department": "HR"},
            headers=_auth_header(token),
        )
        assert res.status_code == 403


def test_user_entitlements_rbac_and_status_update_audit(
    client: TestClient, db_session: Session
) -> None:
    admin_token = _login(client, "admin@company.local", "Admin123!")
    agent_token = _login(client, "agent@company.local", "Agent123!")
    other_emp_token = _login(client, "employee@company.local", "Employee123!")

    onboard_res = client.post(
        "/api/v1/onboarding/new-hire",
        json={"first_name": "Carol", "last_name": "Lee", "department": "Finance"},
        headers=_auth_header(admin_token),
    )
    assert onboard_res.status_code == 201
    onboard_body = onboard_res.json()
    new_user_id = onboard_body["user"]["id"]
    entitlement_id = onboard_body["entitlements"][0]["id"]
    new_hire_token = _login(client, "carol.lee@company.local", onboard_body["temp_password"])

    assert client.get(
        f"/api/v1/users/{new_user_id}/entitlements",
        headers=_auth_header(other_emp_token),
    ).status_code == 403

    self_view = client.get(
        f"/api/v1/users/{new_user_id}/entitlements",
        headers=_auth_header(new_hire_token),
    )
    assert self_view.status_code == 200
    assert [item["resource_name"] for item in self_view.json()] == ["ERP", "Read-Only DB"]

    agent_view = client.get(
        f"/api/v1/users/{new_user_id}/entitlements",
        headers=_auth_header(agent_token),
    )
    assert agent_view.status_code == 200

    emp_patch = client.patch(
        f"/api/v1/entitlements/{entitlement_id}",
        json={"status": "active"},
        headers=_auth_header(new_hire_token),
    )
    assert emp_patch.status_code == 403

    agent_patch = client.patch(
        f"/api/v1/entitlements/{entitlement_id}",
        json={"status": "active"},
        headers=_auth_header(agent_token),
    )
    assert agent_patch.status_code == 200
    assert agent_patch.json()["status"] == "active"

    updated = db_session.get(UserEntitlement, entitlement_id)
    assert updated is not None and updated.status == "active"

    audit_log = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "ENTITLEMENT_STATUS_UPDATED",
            AuditLog.target_id == str(entitlement_id),
        )
    )
    assert audit_log is not None
    assert audit_log.metadata_json["from"] == "pending"
    assert audit_log.metadata_json["to"] == "active"


def test_audit_logs_admin_only_paginated_and_append_only(client: TestClient) -> None:
    admin_token = _login(client, "admin@company.local", "Admin123!")
    agent_token = _login(client, "agent@company.local", "Agent123!")
    emp_token = _login(client, "employee@company.local", "Employee123!")

    assert client.get("/api/v1/audit-logs", headers=_auth_header(emp_token)).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=_auth_header(agent_token)).status_code == 403

    onboard_res = client.post(
        "/api/v1/onboarding/new-hire",
        json={"first_name": "Dan", "last_name": "Ng", "department": "HR"},
        headers=_auth_header(admin_token),
    )
    assert onboard_res.status_code == 201
    ent_id = onboard_res.json()["entitlements"][0]["id"]
    client.patch(
        f"/api/v1/entitlements/{ent_id}",
        json={"status": "active"},
        headers=_auth_header(agent_token),
    )

    page = client.get("/api/v1/audit-logs?limit=1&offset=0", headers=_auth_header(admin_token))
    assert page.status_code == 200
    data = page.json()
    assert data["total"] == 2
    assert len(data["items"]) == 1
    assert data["items"][0]["action"] == "ENTITLEMENT_STATUS_UPDATED"

    assert client.put("/api/v1/audit-logs/1", json={}, headers=_auth_header(admin_token)).status_code in (404, 405)
    assert client.patch("/api/v1/audit-logs/1", json={}, headers=_auth_header(admin_token)).status_code in (404, 405)
    assert client.delete("/api/v1/audit-logs/1", headers=_auth_header(admin_token)).status_code in (404, 405)
