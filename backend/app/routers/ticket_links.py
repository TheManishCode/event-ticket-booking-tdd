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
    issued = ticket_link_service.issue_for_owner(session, user_id=user.id, booking_id=booking_id)
    return TicketLinkResponse(token=issued.token, expires_at=issued.expires_at)


def _response(view: ticket_link_service.TicketView) -> TicketViewResponse:
    return TicketViewResponse(
        booking_id=view.booking_id,
        event_name=view.event_name,
        venue=view.venue,
        format=view.format,
        join_url=view.join_url,
        timezone=view.timezone,
        starts_at=view.starts_at,
        tickets=view.tickets,
        status=view.status,
        admitted=view.admitted,
    )


@router.get(
    "/api/tickets/{token}",
    response_model=TicketViewResponse,
    dependencies=[Depends(public_rate_limit)],
)
def describe(token: str, session: Session = Depends(get_session)) -> TicketViewResponse:
    """Show the pass. Reading it does not spend it."""
    return _response(ticket_link_service.describe(session, token))


@router.post(
    "/api/tickets/{token}/admit",
    response_model=TicketViewResponse,
    dependencies=[Depends(public_rate_limit)],
)
def admit(token: str, session: Session = Depends(get_session)) -> TicketViewResponse:
    """Spend the link. This is the step that happens once, at the door."""
    return _response(ticket_link_service.consume(session, token))
