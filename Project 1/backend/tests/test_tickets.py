from collections.abc import Generator
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import hash_password
from app.db.database import Base, get_db
from app.db.models import AuditLog, Ticket, TicketPriority, TicketStatus, User, UserRole, utcnow
from app.db.seed import seed_users
from app.main import app
from app.services.sla import check_sla_breaches


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    seed_users(db)
    db.add(
        User(
            email="employee2@company.local",
            full_name="Second Employee",
            password_hash=hash_password("Employee123!"),
            role=UserRole.EMPLOYEE.value,
            department="Sales",
        )
    )
    db.commit()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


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


@pytest.mark.parametrize(
    ("priority", "expected_hours"),
    [
        (TicketPriority.CRITICAL.value, 4),
        (TicketPriority.HIGH.value, 12),
        (TicketPriority.MEDIUM.value, 24),
        (TicketPriority.LOW.value, 72),
    ],
)
def test_create_ticket_and_sla_calculation(
    client: TestClient, priority: str, expected_hours: int
) -> None:
    token = _login(client, "employee@company.local", "Employee123!")
    res = client.post(
        "/api/v1/tickets",
        json={
            "title": f"{priority} ticket",
            "description": "Issue details",
            "category": "software",
            "priority": priority,
        },
        headers=_auth_header(token),
    )
    assert res.status_code == 201
    body = res.json()
    assert body["status"] == TicketStatus.OPEN.value
    assert body["priority"] == priority
    assert body["is_sla_breached"] is False
    created = datetime.fromisoformat(body["created_at"])
    sla_due = datetime.fromisoformat(body["sla_due_at"])
    assert sla_due - created == timedelta(hours=expected_hours)


def test_ticket_role_scoped_visibility_and_filters(client: TestClient, db_session: Session) -> None:
    emp1_token = _login(client, "employee@company.local", "Employee123!")
    emp2_token = _login(client, "employee2@company.local", "Employee123!")
    agent_token = _login(client, "agent@company.local", "Agent123!")
    admin_token = _login(client, "admin@company.local", "Admin123!")

    r1 = client.post(
        "/api/v1/tickets",
        json={"title": "Emp1 laptop", "description": "Broken", "category": "hardware", "priority": "high"},
        headers=_auth_header(emp1_token),
    )
    r2 = client.post(
        "/api/v1/tickets",
        json={"title": "Emp2 VPN", "description": "Cannot connect", "category": "network", "priority": "critical"},
        headers=_auth_header(emp2_token),
    )
    assert r1.status_code == 201 and r2.status_code == 201
    t2_id = r2.json()["id"]

    t2 = db_session.get(Ticket, t2_id)
    assert t2 is not None
    t2.is_sla_breached = True
    t2.status = TicketStatus.IN_PROGRESS.value
    db_session.commit()

    emp1_list = client.get("/api/v1/tickets", headers=_auth_header(emp1_token)).json()
    assert len(emp1_list) == 1
    assert emp1_list[0]["title"] == "Emp1 laptop"

    agent_list = client.get("/api/v1/tickets", headers=_auth_header(agent_token)).json()
    admin_list = client.get("/api/v1/tickets", headers=_auth_header(admin_token)).json()
    assert len(agent_list) == 2
    assert len(admin_list) == 2

    filtered = client.get(
        "/api/v1/tickets",
        params={"status": "in_progress", "priority": "critical", "breached": "true"},
        headers=_auth_header(agent_token),
    ).json()
    assert len(filtered) == 1
    assert filtered[0]["id"] == t2_id


def test_patch_ticket_rbac_and_audit_log(client: TestClient, db_session: Session) -> None:
    emp_token = _login(client, "employee@company.local", "Employee123!")
    agent_token = _login(client, "agent@company.local", "Agent123!")
    agent = db_session.scalar(select(User).where(User.email == "agent@company.local"))
    assert agent is not None

    create_res = client.post(
        "/api/v1/tickets",
        json={"title": "Need access", "description": "Git repo", "category": "access", "priority": "medium"},
        headers=_auth_header(emp_token),
    )
    ticket_id = create_res.json()["id"]

    forbidden = client.patch(
        f"/api/v1/tickets/{ticket_id}",
        json={"status": "in_progress"},
        headers=_auth_header(emp_token),
    )
    assert forbidden.status_code == 403

    updated = client.patch(
        f"/api/v1/tickets/{ticket_id}",
        json={"status": "in_progress", "priority": "high", "assignee_id": agent.id},
        headers=_auth_header(agent_token),
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["status"] == "in_progress"
    assert body["priority"] == "high"
    assert body["assignee_id"] == agent.id

    logs = list(
        db_session.scalars(
            select(AuditLog).where(
                AuditLog.action == "TICKET_STATUS_CHANGED",
                AuditLog.target_id == str(ticket_id),
            )
        ).all()
    )
    assert len(logs) == 1
    assert logs[0].actor_id == agent.id
    assert logs[0].metadata_json == {"from": "open", "to": "in_progress"}


def test_comments_rbac_and_internal_filtering(client: TestClient) -> None:
    emp1_token = _login(client, "employee@company.local", "Employee123!")
    emp2_token = _login(client, "employee2@company.local", "Employee123!")
    agent_token = _login(client, "agent@company.local", "Agent123!")

    create_res = client.post(
        "/api/v1/tickets",
        json={"title": "Email issue", "description": "Bounce", "category": "software", "priority": "low"},
        headers=_auth_header(emp1_token),
    )
    ticket_id = create_res.json()["id"]

    other_emp_post = client.post(
        f"/api/v1/tickets/{ticket_id}/comments",
        json={"body": "Me too", "is_internal": False},
        headers=_auth_header(emp2_token),
    )
    assert other_emp_post.status_code == 403

    emp_internal = client.post(
        f"/api/v1/tickets/{ticket_id}/comments",
        json={"body": "Trying internal", "is_internal": True},
        headers=_auth_header(emp1_token),
    )
    assert emp_internal.status_code == 403

    emp_public = client.post(
        f"/api/v1/tickets/{ticket_id}/comments",
        json={"body": "Public update", "is_internal": False},
        headers=_auth_header(emp1_token),
    )
    assert emp_public.status_code == 201

    agent_internal = client.post(
        f"/api/v1/tickets/{ticket_id}/comments",
        json={"body": "Internal triage note", "is_internal": True},
        headers=_auth_header(agent_token),
    )
    assert agent_internal.status_code == 201

    emp_comments = client.get(f"/api/v1/tickets/{ticket_id}/comments", headers=_auth_header(emp1_token)).json()
    assert len(emp_comments) == 1
    assert emp_comments[0]["body"] == "Public update"
    assert emp_comments[0]["is_internal"] is False

    agent_comments = client.get(f"/api/v1/tickets/{ticket_id}/comments", headers=_auth_header(agent_token)).json()
    assert len(agent_comments) == 2
    assert [c["is_internal"] for c in agent_comments] == [False, True]

    other_emp_get = client.get(f"/api/v1/tickets/{ticket_id}/comments", headers=_auth_header(emp2_token))
    assert other_emp_get.status_code == 403


def test_check_sla_breaches_flags_overdue_and_logs_once(db_session: Session) -> None:
    emp = db_session.scalar(select(User).where(User.email == "employee@company.local"))
    assert emp is not None
    now = utcnow()

    overdue_open = Ticket(
        title="Overdue open",
        description="Needs fix",
        category="network",
        priority="critical",
        status=TicketStatus.OPEN.value,
        requester_id=emp.id,
        sla_due_at=now - timedelta(hours=1),
        is_sla_breached=False,
    )
    future_open = Ticket(
        title="Future open",
        description="Within SLA",
        category="software",
        priority="low",
        status=TicketStatus.OPEN.value,
        requester_id=emp.id,
        sla_due_at=now + timedelta(hours=10),
        is_sla_breached=False,
    )
    overdue_resolved = Ticket(
        title="Overdue resolved",
        description="Already done",
        category="hardware",
        priority="high",
        status=TicketStatus.RESOLVED.value,
        requester_id=emp.id,
        sla_due_at=now - timedelta(hours=2),
        is_sla_breached=False,
    )
    db_session.add_all([overdue_open, future_open, overdue_resolved])
    db_session.commit()

    breached = check_sla_breaches(db_session)
    assert [t.id for t in breached] == [overdue_open.id]

    db_session.refresh(overdue_open)
    db_session.refresh(future_open)
    db_session.refresh(overdue_resolved)
    assert overdue_open.is_sla_breached is True
    assert future_open.is_sla_breached is False
    assert overdue_resolved.is_sla_breached is False

    logs = list(db_session.scalars(select(AuditLog).where(AuditLog.action == "TICKET_SLA_BREACHED")).all())
    assert len(logs) == 1
    assert logs[0].target_id == str(overdue_open.id)

    assert check_sla_breaches(db_session) == []
    logs_after = list(db_session.scalars(select(AuditLog).where(AuditLog.action == "TICKET_SLA_BREACHED")).all())
    assert len(logs_after) == 1
