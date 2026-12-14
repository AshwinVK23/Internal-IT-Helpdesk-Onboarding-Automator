import re
import secrets

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import (
    AuditLog,
    EntitlementStatus,
    Ticket,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    User,
    UserEntitlement,
    utcnow,
)
from app.schemas.onboarding import NewHireRequest
from app.services.sla import calculate_sla_due_at

DEPARTMENT_ENTITLEMENTS: dict[str, list[str]] = {
    "engineering": ["VPN", "GitHub", "Staging DB"],
    "finance": ["ERP", "Read-Only DB"],
    "hr": ["HRIS", "Payroll"],
}
DEFAULT_ENTITLEMENTS: list[str] = ["Email", "Slack"]


def _generate_corp_email(first_name: str, last_name: str) -> str:
    first = re.sub(r"[^a-z0-9]", "", first_name.strip().lower())
    last = re.sub(r"[^a-z0-9]", "", last_name.strip().lower())
    if not first or not last:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="First and last name must contain alphanumeric characters",
        )
    return f"{first}.{last}@company.local"


def onboard_new_hire(db: Session, actor_id: int, payload: NewHireRequest) -> dict:
    email = _generate_corp_email(payload.first_name, payload.last_name)
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with generated email already exists",
        )

    temp_password = secrets.token_urlsafe(12)
    department = payload.department.strip()
    resources = DEPARTMENT_ENTITLEMENTS.get(department.lower(), DEFAULT_ENTITLEMENTS)
    now = utcnow()

    try:
        user = User(
            email=email,
            full_name=f"{payload.first_name.strip()} {payload.last_name.strip()}",
            password_hash=hash_password(temp_password),
            role=payload.role.value,
            department=department,
        )
        db.add(user)
        db.flush()

        entitlements = [
            UserEntitlement(
                user_id=user.id,
                resource_name=resource,
                status=EntitlementStatus.PENDING.value,
                granted_by=actor_id,
            )
            for resource in resources
        ]
        db.add_all(entitlements)

        ticket = Ticket(
            title=f"Provision access for {user.full_name}",
            description=f"Provision {department} entitlements: {', '.join(resources)}",
            category=TicketCategory.ACCESS.value,
            priority=TicketPriority.HIGH.value,
            status=TicketStatus.OPEN.value,
            requester_id=actor_id,
            sla_due_at=calculate_sla_due_at(TicketPriority.HIGH, now),
            created_at=now,
            updated_at=now,
        )
        db.add(ticket)
        db.flush()

        db.add(
            AuditLog(
                actor_id=actor_id,
                action="USER_ONBOARDED",
                target_type="user",
                target_id=str(user.id),
                metadata_json={
                    "email": user.email,
                    "department": user.department,
                    "entitlements": resources,
                    "ticket_id": ticket.id,
                },
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)
    for entitlement in entitlements:
        db.refresh(entitlement)

    return {
        "user": user,
        "temp_password": temp_password,
        "entitlements": entitlements,
        "ticket_id": ticket.id,
    }
