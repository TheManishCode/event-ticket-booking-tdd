"""The written policies this project answers questions from.

Kept as data rather than prose in a template so the retriever, the eval and the
answer all read the same text.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    id: str
    title: str
    text: str


POLICIES: tuple[Policy, ...] = (
    Policy(
        id="policy:booking",
        title="Booking tickets",
        text=(
            "You must be signed in to book. A booking takes between 1 and 20 tickets, and never more "
            "than the seats remaining for that event. Seats are taken out of inventory at the moment the "
            "booking succeeds, so two people booking the last seat at the same time cannot both succeed. "
            "Every booking records the number of tickets, the price per ticket at the time of booking, the "
            "total paid and the time of booking. A retried booking that carries the same idempotency key "
            "returns the original booking instead of taking more seats. You can find your bookings on the "
            "My bookings page."
        ),
    ),
    Policy(
        id="policy:cancellation",
        title="Cancelling a booking",
        text=(
            "You can cancel a booking up to the moment the event starts. Only the person who made the "
            "booking can cancel it, and a booking cannot be cancelled twice. Cancelling marks the booking "
            "as cancelled and returns its seats to the event immediately, so somebody else can book them. "
            "Once the event has started, cancellation is no longer possible."
        ),
    ),
    Policy(
        id="policy:payment",
        title="Prices and payment",
        text=(
            "Each event has a price per ticket. The price is fixed when you confirm a booking: "
            "the price you see is the price you pay, because it is stored on the booking, so an "
            "administrator changing the ticket price later does "
            "not change what an existing booking cost. Prices are shown in Indian rupees and include tax. "
            "A free event shows a price of zero and still needs a booking."
        ),
    ),
    Policy(
        id="policy:holds",
        title="Holding seats while you decide",
        text=(
            "When the hold feature is enabled, you can hold seats for ten minutes while you decide. A hold "
            "takes the seats out of inventory the same way a booking does. Confirming a hold turns it into a "
            "booking at the price you were shown. Releasing a hold, or letting it expire, returns the seats "
            "to the event. A hold belongs to the person who created it."
        ),
    ),
    Policy(
        id="policy:accessibility",
        title="Accessibility at our venues",
        text=(
            "Every venue has step-free access from the street to the seating area, and a wheelchair space "
            "with a companion seat beside it. Companion seats are booked as ordinary tickets; the wheelchair "
            "space itself is free and does not need a ticket. Assistance dogs are welcome. If you need "
            "anything else, contact the venue before the event and they will arrange it."
        ),
    ),
    Policy(
        id="policy:venues",
        title="Venues and timings",
        text=(
            "Doors open 60 minutes before the advertised start time. The start time on the event listing is "
            "when the performance begins, not when doors open. Venue addresses appear on each event page. "
            "Latecomers are admitted at a suitable break in the performance."
        ),
    ),
)
