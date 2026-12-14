from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import EntitlementStatus, UserRole
from app.schemas.auth import UserResponse


class NewHireRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    department: str = Field(..., min_length=1, max_length=128)
    role: UserRole = UserRole.EMPLOYEE


class EntitlementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    resource_name: str
    status: str
    granted_by: int | None
    updated_at: datetime


class EntitlementUpdate(BaseModel):
    status: EntitlementStatus


class NewHireResponse(BaseModel):
    user: UserResponse
    temp_password: str
    entitlements: list[EntitlementResponse]
    ticket_id: int
