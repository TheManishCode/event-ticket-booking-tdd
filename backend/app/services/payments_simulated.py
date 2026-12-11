"""A simulated provider: the real code path with no money behind it.

The demo has no gateway account and should not need one, so the seam gets an
implementation that behaves like a provider where it matters. The charge is a
separate step that can be declined, the reference it returns is stamped
SIMULATED so nothing downstream can mistake it for a real charge, and the
webhook that follows a real payment is the same shape a real one sends.

The outcome is chosen by the card, never at random. A demo that sometimes
declines is a demo nobody can reproduce, and a test that sometimes passes is not
a test. The card numbers are the well-known test numbers, so the behaviour is
recognisable rather than invented.
"""

import uuid
from decimal import Decimal

from app.services.payments import (
    STATUS_DECLINED,
    STATUS_SUCCEEDED,
    PaymentIntent,
    PaymentResult,
    RefundResult,
)

SIMULATED_PREFIX = "SIMULATED"

# Card number to (status, reason). The first one succeeds; the rest are the
# refusals a person actually meets.
CARDS: dict[str, tuple[str, str | None]] = {
    "4242424242424242": (STATUS_SUCCEEDED, None),
    "4000000000000002": (STATUS_DECLINED, "the card was declined"),
    "4000000000009995": (STATUS_DECLINED, "there were not enough funds"),
    "4000000000000069": (STATUS_DECLINED, "the card has expired"),
}
DEFAULT_CARD = "4242424242424242"


class SimulatedGateway:
    """What the app charges through when no real provider is configured."""

    def __init__(self) -> None:
        self.charges: list[PaymentIntent] = []
        self.refunds: list[tuple[str, Decimal]] = []

    def charge(self, intent: PaymentIntent) -> PaymentResult:
        """Take the money that does not exist, and say what a real one would say."""
        self.charges.append(intent)
        card = (intent.payment_method or DEFAULT_CARD).strip().replace(" ", "")
        outcome, reason = CARDS.get(
            card, (STATUS_DECLINED, "that card is not one of the demo cards")
        )
        if outcome != STATUS_SUCCEEDED:
            return PaymentResult(status=outcome, reason=reason)
        return PaymentResult(
            status=STATUS_SUCCEEDED,
            reference=f"{SIMULATED_PREFIX}-{uuid.uuid4().hex[:16].upper()}",
        )

    def refund(self, reference: str, amount: Decimal) -> RefundResult:
        """Give back the money that never moved, and hand back a reference for it."""
        self.refunds.append((reference, amount))
        return RefundResult(
            reference=f"{SIMULATED_PREFIX}-REFUND-{uuid.uuid4().hex[:12].upper()}",
            amount=amount,
        )
