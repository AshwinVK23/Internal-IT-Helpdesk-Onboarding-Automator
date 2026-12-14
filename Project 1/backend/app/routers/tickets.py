from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import (
    AuditLog,
    Ticket,
    TicketComment,
    TicketPriority,
    TicketStatus,
    User,
    UserRole,
    utcnow,
)
from app.schemas.ticket import (
    TicketCommentCreate,
    TicketCommentResponse,
    TicketCreate,
    TicketResponse,
    TicketUpdate,
)
from app.services.sla import calculate_sla_due_at

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])

ALL_ROLES = [UserRole.EMPLOYEE.value, UserRole.IT_AGENT.value, UserRole.ADMIN.value]
STAFF_ROLES = [UserRole.IT_AGENT.value, UserRole.ADMIN.value]


def _get_ticket_or_404(db: Session, ticket_id: int) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket


@router.post("", status_code=http_status.HTTP_201_CREATED, response_model=TicketResponse)
def create_ticket(
    payload: TicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(ALL_ROLES)),
) -> Ticket:
    now = utcnow()
    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        category=payload.category.value,
        priority=payload.priority.value,
        status=TicketStatus.OPEN.value,
        requester_id=current_user.id,
        sla_due_at=calculate_sla_due_at(payload.priority, now),
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket


@router.get("", response_model=list[TicketResponse])
def list_tickets(
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    breached: bool | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(ALL_ROLES)),
) -> list[Ticket]:
    stmt = select(Ticket)
    if current_user.role == UserRole.EMPLOYEE.value:
        stmt = stmt.where(Ticket.requester_id == current_user.id)
    if status is not None:
        stmt = stmt.where(Ticket.status == status.value)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority.value)
    if breached is not None:
        stmt = stmt.where(Ticket.is_sla_breached.is_(breached))
    stmt = stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc())
    return list(db.scalars(stmt).all())


@router.patch("/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(STAFF_ROLES)),
) -> Ticket:
    ticket = _get_ticket_or_404(db, ticket_id)
    old_status = ticket.status

    if payload.status is not None:
        ticket.status = payload.status.value
    if payload.priority is not None:
        ticket.priority = payload.priority.value
    if "assignee_id" in payload.model_fields_set:
        if payload.assignee_id is not None and db.get(User, payload.assignee_id) is None:
            raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Assignee not found")
        ticket.assignee_id = payload.assignee_id

    if payload.status is not None and ticket.status != old_status:
        db.add(
            AuditLog(
                actor_id=current_user.id,
                action="TICKET_STATUS_CHANGED",
                target_type="ticket",
                target_id=str(ticket.id),
                metadata_json={"from": old_status, "to": ticket.status},
            )
        )

    db.commit()
    db.refresh(ticket)
    return ticket


@router.post("/{ticket_id}/comments", status_code=http_status.HTTP_201_CREATED, response_model=TicketCommentResponse)
def create_comment(
    ticket_id: int,
    payload: TicketCommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(ALL_ROLES)),
) -> TicketComment:
    ticket = _get_ticket_or_404(db, ticket_id)
    if current_user.role == UserRole.EMPLOYEE.value:
        if ticket.requester_id != current_user.id:
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        if payload.is_internal:
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="Employees cannot post internal comments",
            )

    comment = TicketComment(
        ticket_id=ticket.id,
        author_id=current_user.id,
        body=payload.body,
        is_internal=payload.is_internal,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment


@router.get("/{ticket_id}/comments", response_model=list[TicketCommentResponse])
def list_comments(
    ticket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(ALL_ROLES)),
) -> list[TicketComment]:
    ticket = _get_ticket_or_404(db, ticket_id)
    if current_user.role == UserRole.EMPLOYEE.value and ticket.requester_id != current_user.id:
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    stmt = select(TicketComment).where(TicketComment.ticket_id == ticket.id)
    if current_user.role == UserRole.EMPLOYEE.value:
        stmt = stmt.where(TicketComment.is_internal.is_(False))
    stmt = stmt.order_by(TicketComment.created_at.asc(), TicketComment.id.asc())
    return list(db.scalars(stmt).all())
