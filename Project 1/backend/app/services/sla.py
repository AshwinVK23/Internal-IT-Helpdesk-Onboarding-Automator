from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.db.models import AuditLog, Ticket, TicketPriority, TicketStatus, utcnow

SLA_HOURS: dict[str, int] = {
    TicketPriority.CRITICAL.value: 4,
    TicketPriority.HIGH.value: 12,
    TicketPriority.MEDIUM.value: 24,
    TicketPriority.LOW.value: 72,
}


def calculate_sla_due_at(
    priority: str | TicketPriority, created_at: datetime | None = None
) -> datetime:
    base = created_at or utcnow()
    key = priority.value if isinstance(priority, TicketPriority) else priority
    return base + timedelta(hours=SLA_HOURS[key])


def check_sla_breaches(db: Session) -> list[Ticket]:
    now = utcnow()
    breached = list(
        db.scalars(
            select(Ticket).where(
                Ticket.status.in_([TicketStatus.OPEN.value, TicketStatus.IN_PROGRESS.value]),
                Ticket.is_sla_breached.is_(False),
                Ticket.sla_due_at.is_not(None),
                Ticket.sla_due_at < now,
            )
        ).all()
    )
    for ticket in breached:
        ticket.is_sla_breached = True
        db.add(
            AuditLog(
                actor_id=None,
                action="TICKET_SLA_BREACHED",
                target_type="ticket",
                target_id=str(ticket.id),
                metadata_json={
                    "priority": ticket.priority,
                    "sla_due_at": ticket.sla_due_at.isoformat() if ticket.sla_due_at else None,
                },
            )
        )
    if breached:
        db.commit()
    return breached


def run_sla_breach_job() -> None:
    with SessionLocal() as db:
        check_sla_breaches(db)
