from collections.abc import Generator

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.rbac import require_role
from app.db.database import Base, get_db
from app.db.models import User, UserRole
from app.db.seed import seed_users
from app.main import app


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


def test_health(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_seed_idempotency(db_session: Session) -> None:
    seed_users(db_session)
    users = db_session.scalars(select(User)).all()
    assert len(users) == 3


def test_login_success(client: TestClient) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@company.local", "password": "Admin123!"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str) and len(body["access_token"]) > 0


def test_login_invalid_credentials(client: TestClient) -> None:
    bad_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@company.local", "password": "WrongPassword"},
    )
    assert bad_pw.status_code == 401

    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@company.local", "password": "Admin123!"},
    )
    assert unknown.status_code == 401


def test_me_authenticated_and_unauthenticated(client: TestClient) -> None:
    unauth = client.get("/api/v1/auth/me")
    assert unauth.status_code == 401

    bad_token = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.token.value"},
    )
    assert bad_token.status_code == 401

    token = _login(client, "employee@company.local", "Employee123!")
    res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    body = res.json()
    assert body["email"] == "employee@company.local"
    assert body["role"] == UserRole.EMPLOYEE.value


def test_rbac_unauthorized_role_returns_403(db_session: Session) -> None:
    from fastapi import FastAPI

    rbac_app = FastAPI()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    rbac_app.dependency_overrides[get_db] = override_get_db

    @rbac_app.get("/admin-only")
    def admin_only(current_user: User = Depends(require_role([UserRole.ADMIN.value]))) -> dict[str, str]:
        return {"email": current_user.email}

    with TestClient(rbac_app) as rbac_client:
        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app) as auth_client:
            employee_token = _login(auth_client, "employee@company.local", "Employee123!")
            agent_token = _login(auth_client, "agent@company.local", "Agent123!")
            admin_token = _login(auth_client, "admin@company.local", "Admin123!")
        app.dependency_overrides.clear()

        emp_res = rbac_client.get("/admin-only", headers={"Authorization": f"Bearer {employee_token}"})
        assert emp_res.status_code == 403

        agent_res = rbac_client.get("/admin-only", headers={"Authorization": f"Bearer {agent_token}"})
        assert agent_res.status_code == 403

        admin_res = rbac_client.get("/admin-only", headers={"Authorization": f"Bearer {admin_token}"})
        assert admin_res.status_code == 200
        assert admin_res.json() == {"email": "admin@company.local"}


def test_frontend_static_served(client: TestClient) -> None:
    index_res = client.get("/")
    assert index_res.status_code == 200
    assert "text/html" in index_res.headers["content-type"]

    js_res = client.get("/app.js")
    assert js_res.status_code == 200
    assert "javascript" in js_res.headers["content-type"]
