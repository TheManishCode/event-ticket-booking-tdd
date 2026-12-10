"""The retrieval index is built once and rebuilt when the catalogue changes.

`/api/ask` used to rebuild over every policy and every event row on each call,
which made a public endpoint a CPU amplifier. The cache is keyed on a
fingerprint of the catalogue, not on a timer: a timer serves stale answers and a
manual invalidation is the bug nobody remembers to call.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.event import Event
from app.retrieval import service as retrieval


def _add_event(session: Session, code: str, seats: int = 10) -> Event:
    event = Event(
        event_code=code,
        name=f"Cache Night {code}",
        venue="Bengaluru",
        category="concert",
        starts_at=datetime.now(timezone.utc) + timedelta(days=5),
        ticket_price=Decimal("100.00"),
        seats_total=seats,
        seats_available=seats,
    )
    session.add(event)
    session.commit()
    return event


def test_the_same_catalogue_is_indexed_once(db_session) -> None:
    _add_event(db_session, "KATA-CACHE-1")

    first = retrieval.get_index(db_session)
    second = retrieval.get_index(db_session)

    assert first is second


def test_a_new_event_rebuilds_the_index(db_session) -> None:
    _add_event(db_session, "KATA-CACHE-1")
    before = retrieval.get_index(db_session)

    _add_event(db_session, "KATA-CACHE-2")
    after = retrieval.get_index(db_session)

    assert before is not after
    assert any("KATA-CACHE-2" in chunk.text for chunk in after.chunks)


def test_a_seat_change_rebuilds_the_index(db_session) -> None:
    event = _add_event(db_session, "KATA-CACHE-1", seats=10)
    before = retrieval.get_index(db_session)

    # Seven seats sold, arranged the way the app sells them: the count moves and a
    # booking exists to account for it.
    from app.core.security import hash_password
    from app.models.booking import Booking
    from app.models.user import User
    from app.repositories import event_repository

    buyer = User(email="cache-buyer@example.com", password_hash=hash_password("cache password"), role="user")
    db_session.add(buyer)
    db_session.flush()
    assert event_repository.decrement_seats(db_session, event.id, 7) == 3
    db_session.add(
        Booking(
            user_id=buyer.id,
            event_id=event.id,
            tickets=7,
            unit_price=event.ticket_price,
            total_price=event.ticket_price * 7,
            status="confirmed",
        )
    )
    db_session.commit()
    # The seat moves are Core UPDATEs, so the identity map still holds the old row.
    db_session.expire_all()

    after = retrieval.get_index(db_session)

    assert before is not after
    assert any("3 of 10 seats" in chunk.text for chunk in after.chunks)
