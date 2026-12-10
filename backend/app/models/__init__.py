"""Import every model so metadata is complete wherever Base is used."""

from app.models.booking import Booking
from app.models.event import Event
from app.models.recovery_code import RecoveryCode
from app.models.user import User

__all__ = ["Booking", "Event", "RecoveryCode", "User"]
from app.models.auth_session import AuthSession  # noqa: F401
from app.models.change_log import ChangeLog  # noqa: F401
from app.models.hold import Hold  # noqa: F401
from app.models.ticket_link import TicketLink  # noqa: F401
