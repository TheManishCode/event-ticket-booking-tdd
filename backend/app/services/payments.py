"""Taking money, behind a seam.

No gateway is configured, deliberately, and for the same reason as the mail
provider: taking payments needs an account in the owner's name, and that is his
decision rather than one this code can make for him. What exists here is the
shape a gateway plugs into, so that choosing one is an adapter behind an
interface rather than a change to the booking path.

The seam is also explicit about the unconfigured case. A gateway that is not
there does not silently pretend a card was charged: it says so, and the caller
decides what a booking means without a payment. Right now that is the honest
answer, because the demo sells tickets that are free to hold.
"""

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.core.config import get_settings

STATUS_SUCCEEDED = "succeeded"
STATUS_DECLINED = "declined"
STATUS_SKIPPED = "skipped"

# What the app can charge in. One value until a gateway says otherwise: a
# multi-currency catalogue is a product decision, not a detail to guess at.
CURRENCY = "INR"


@dataclass(frozen=True)
class PaymentIntent:
    """What is being charged, in the terms a gateway needs.

    The idempotency key is the caller's, not ours: a retried checkout must reach
    the gateway as the same charge, so a dropped response cannot become two
    payments for one booking.
    """

    idempotency_key: str
    amount: Decimal
    currency: str
    description: str
    # What to charge, in the provider's own terms: a card token from its client
    # SDK, never a card number. None means "the provider's default instrument",
    # which is what the demo's simulated gateway reads as its happy-path card.
    payment_method: str | None = None


@dataclass(frozen=True)
class PaymentResult:
    status: str
    reference: str | None = None
    reason: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == STATUS_SUCCEEDED


@dataclass(frozen=True)
class RefundResult:
    reference: str | None
    amount: Decimal
    reason: str | None = None


class Gateway(Protocol):
    """What a real provider has to be able to do. Nothing else is called."""

    def charge(self, intent: PaymentIntent) -> PaymentResult: ...

    def refund(self, reference: str, amount: Decimal) -> RefundResult: ...


class RecordingGateway:
    """Keeps every call in memory. Tests use it; the app never does."""

    def __init__(self, *, outcome: str = STATUS_SUCCEEDED) -> None:
        self.charges: list[PaymentIntent] = []
        self.results: list[PaymentResult] = []
        self.refunds: list[tuple[str, Decimal]] = []
        self._outcome = outcome

    def charge(self, intent: PaymentIntent) -> PaymentResult:
        self.charges.append(intent)
        if self._outcome != STATUS_SUCCEEDED:
            result = PaymentResult(status=self._outcome, reason="the card was declined")
        else:
            result = PaymentResult(status=STATUS_SUCCEEDED, reference=f"test_{uuid.uuid4().hex[:12]}")
        self.results.append(result)
        return result

    def refund(self, reference: str, amount: Decimal) -> RefundResult:
        self.refunds.append((reference, amount))
        return RefundResult(reference=f"refund_{uuid.uuid4().hex[:12]}", amount=amount)


_gateway: Gateway | None = None


def get_gateway() -> Gateway | None:
    """The configured gateway, or None when there is no provider yet."""
    return _gateway


def set_gateway(gateway: Gateway | None) -> None:
    """Install a gateway. Tests use this; a real provider plugs in the same way."""
    global _gateway
    _gateway = gateway


def gateway_from_settings() -> Gateway | None:
    """The provider this environment asks for, or None when it asks for nothing.

    Imported here rather than at the top of the module because the simulated
    provider imports this one for the shared types: a module-level import would
    be a cycle.
    """
    provider = get_settings().payment_provider.strip().lower()
    if provider in ("", "none"):
        return None
    if provider == "simulated":
        from app.services.payments_simulated import SimulatedGateway

        return SimulatedGateway()
    raise RuntimeError(f"payment_provider={provider!r} is not a provider this app knows")


def charge(intent: PaymentIntent) -> PaymentResult:
    """Charge, or say plainly that nothing was charged because nothing is set up.

    `skipped` is not a success and must never be read as one: a caller that needs
    money to have moved has to check for `succeeded`.
    """
    gateway = get_gateway()
    if gateway is None:
        logging.getLogger("app.payments").info(
            "payment_skipped reason=no_gateway amount=%s currency=%s", intent.amount, intent.currency
        )
        return PaymentResult(status=STATUS_SKIPPED, reason="no payment provider is configured")
    result = gateway.charge(intent)
    logging.getLogger("app.payments").info(
        "payment_attempted status=%s amount=%s currency=%s reference=%s",
        result.status,
        intent.amount,
        intent.currency,
        result.reference,
    )
    return result


def refund(reference: str, amount: Decimal) -> RefundResult:
    """Give money back. A refund with no provider is a no-op, not a lie."""
    gateway = get_gateway()
    if gateway is None:
        logging.getLogger("app.payments").info(
            "refund_skipped reason=no_gateway reference=%s amount=%s", reference, amount
        )
        return RefundResult(reference=None, amount=amount, reason="no payment provider is configured")
    result = gateway.refund(reference, amount)
    logging.getLogger("app.payments").info(
        "refund_attempted reference=%s amount=%s", reference, amount
    )
    return result
