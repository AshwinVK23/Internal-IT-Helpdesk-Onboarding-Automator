from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import AuditLog, User, UserEntitlement, UserRole, utcnow
from app.schemas.onboarding import (
    EntitlementResponse,
    EntitlementUpdate,
    NewHireRequest,
    NewHireResponse,
)
from app.services.onboarding import onboard_new_hire
from app.services.webhooks import dispatch_webhook

router = APIRouter(prefix="/api/v1", tags=["onboarding"])

ALL_ROLES = [UserRole.EMPLOYEE.value, UserRole.IT_AGENT.value, UserRole.ADMIN.value]
STAFF_ROLES = [UserRole.IT_AGENT.value, UserRole.ADMIN.value]


@router.post("/onboarding/new-hire", status_code=status.HTTP_201_CREATED, response_model=NewHireResponse)
def create_new_hire(
    payload: NewHireRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role([UserRole.ADMIN.value])),
) -> NewHireResponse:
    result = onboard_new_hire(db, current_user.id, payload)
    user = result["user"]
    entitlements = result["entitlements"]
    background_tasks.add_task(
        dispatch_webhook,
        "USER_ONBOARDED",
        {
            "user_id": user.id,
            "email": user.email,
            "department": user.department,
            "entitlements": [item.resource_name for item in entitlements],
            "ticket_id": result["ticket_id"],
        },
    )
    return NewHireResponse(**result)


@router.get("/users/{user_id}/entitlements", response_model=list[EntitlementResponse])
def list_user_entitlements(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(ALL_ROLES)),
) -> list[UserEntitlement]:
    if current_user.role == UserRole.EMPLOYEE.value and current_user.id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return list(
        db.scalars(
            select(UserEntitlement)
            .where(UserEntitlement.user_id == user_id)
            .order_by(UserEntitlement.id.asc())
        ).all()
    )


@router.patch("/entitlements/{entitlement_id}", response_model=EntitlementResponse)
def update_entitlement(
    entitlement_id: int,
    payload: EntitlementUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(STAFF_ROLES)),
) -> UserEntitlement:
    entitlement = db.get(UserEntitlement, entitlement_id)
    if entitlement is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entitlement not found")

    old_status = entitlement.status
    entitlement.status = payload.status.value
    entitlement.granted_by = current_user.id
    entitlement.updated_at = utcnow()

    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="ENTITLEMENT_STATUS_UPDATED",
            target_type="user_entitlement",
            target_id=str(entitlement.id),
            metadata_json={
                "user_id": entitlement.user_id,
                "resource_name": entitlement.resource_name,
                "from": old_status,
                "to": entitlement.status,
            },
        )
    )
    db.commit()
    db.refresh(entitlement)
    return entitlement
