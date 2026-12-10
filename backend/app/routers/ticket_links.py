"""Issue a single-use admission link, and the public endpoint that redeems one."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.rate_limit import public_rate_limit
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.ticket_link import TicketLinkResponse, TicketViewResponse
from app.services import ticket_link_service

router = APIRouter(tags=["tickets"])


@router.post(
    "/api/bookings/{booking_id}/ticket-link",
    response_model=TicketLinkResponse,
    status_code=201,
)
def issue_link(
    booking_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TicketLinkResponse:
    issued = ticket_link_service.issue_for_owner(
        session, user_id=user.id, booking_id=booking_id
    )
    return TicketLinkResponse(token=issued.token, expires_at=issued.expires_at)


@router.get(
    "/api/tickets/{token}",
    response_model=TicketViewResponse,
    dependencies=[Depends(public_rate_limit)],
)
def redeem(token: str, session: Session = Depends(get_session)) -> TicketViewResponse:
    """No session required: the encrypted single-use token is the credential."""
    view = ticket_link_service.consume(session, token)
    return TicketViewResponse(
        booking_id=view.booking_id,
        event_name=view.event_name,
        venue=view.venue,
        starts_at=view.starts_at,
        tickets=view.tickets,
        status=view.status,
    )
