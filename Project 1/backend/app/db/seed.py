from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.database import Base, SessionLocal, engine
from app.db.models import User, UserRole

SEED_USERS = [
    {
        "email": "admin@company.local",
        "full_name": "System Admin",
        "password": "Admin123!",
        "role": UserRole.ADMIN.value,
        "department": "IT",
    },
    {
        "email": "agent@company.local",
        "full_name": "IT Support Agent",
        "password": "Agent123!",
        "role": UserRole.IT_AGENT.value,
        "department": "IT",
    },
    {
        "email": "employee@company.local",
        "full_name": "Jane Employee",
        "password": "Employee123!",
        "role": UserRole.EMPLOYEE.value,
        "department": "Engineering",
    },
]


def seed_users(db: Session) -> list[User]:
    users: list[User] = []
    created = False
    for entry in SEED_USERS:
        user = db.scalar(select(User).where(User.email == entry["email"]))
        if user is None:
            user = User(
                email=entry["email"],
                full_name=entry["full_name"],
                password_hash=hash_password(entry["password"]),
                role=entry["role"],
                department=entry["department"],
            )
            db.add(user)
            created = True
        users.append(user)
    if created:
        db.commit()
        for user in users:
            db.refresh(user)
    return users


if __name__ == "__main__":
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        seed_users(session)
