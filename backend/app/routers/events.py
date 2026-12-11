"""Event endpoints: public reads, administrator writes."""

import uuid
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.security import require_admin
from app.models.event import Event
from app.models.user import User
from app.schemas.event import AddSeatsRequest, Category, EventCreate, EventResponse, EventUpdate
from app.services import event_service

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=list[EventResponse])
def list_events(session: Session = Depends(get_session)) -> list[Event]:
    return event_service.list_upcoming(session)


def _filter(value: str | None) -> str | None:
    """A blank filter, trimmed and ignored."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


@router.get("/search", response_model=list[EventResponse])
def search_events(
    name: str | None = Query(default=None, max_length=200),
    venue: str | None = Query(default=None, max_length=200),
    category: Category | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    only_upcoming: bool = True,
    session: Session = Depends(get_session),
) -> list[Event]:
    # A search box someone typed a space into is an empty search box, not a
    # search for a space: a filter that is blank after trimming is no filter.
    return event_service.search(
        session,
        name=_filter(name),
        venue=_filter(venue),
        category=category,
        date_from=date_from,
        date_to=date_to,
        min_price=min_price,
        max_price=max_price,
        only_upcoming=only_upcoming,
    )


@router.get("/{event_id}", response_model=EventResponse)
def get_event(event_id: uuid.UUID, session: Session = Depends(get_session)) -> Event:
    return event_service.get_or_404(session, event_id)


@router.post("", response_model=EventResponse, status_code=201)
def create_event(
    payload: EventCreate,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> Event:
    return event_service.create(session, payload, created_by=admin.id, actor=admin)


@router.put("/{event_id}", response_model=EventResponse)
def update_event(
    event_id: uuid.UUID,
    payload: EventUpdate,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> Event:
    return event_service.update(session, event_id, payload, actor=admin)


@router.delete("/{event_id}", status_code=204)
def delete_event(
    event_id: uuid.UUID,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> Response:
    event_service.delete(session, event_id, actor=admin)
    return Response(status_code=204)


@router.post("/{event_id}/add-seats", response_model=EventResponse)
def add_seats(
    event_id: uuid.UUID,
    payload: AddSeatsRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
) -> Event:
    return event_service.add_seats(session, event_id, payload)
