# The payment seam: what it does, and what it does not

Written so a gateway can be chosen against it. No gateway is configured, and that
is deliberate: taking money needs an account in the owner's name, so the choice
is his rather than something this code decides.

## What exists

- `Gateway` in `backend/app/services/payments.py` is a two-method interface:
  `charge(intent) -> PaymentResult` and `refund(reference, amount) -> RefundResult`.
  A provider plugs in by implementing those two methods. Nothing else is called.
- `PaymentIntent` carries the idempotency key, the amount as a decimal, the
  currency, and a description. The key is `hold:<hold id>`, so a retried checkout
  reaches the provider as the same charge rather than a second one.
- `payments.charge()` and `payments.refund()` are the only calls the app makes.
  With no gateway installed they answer `skipped`, log
  `payment_skipped reason=no_gateway`, and never pretend a card was charged.
- The booking path already treats payment as part of the transaction:
  - it extends the hold for a payment window before charging, so the seats cannot
    be reaped mid-charge;
  - a `declined` answer rolls back and returns 402 `PAYMENT_DECLINED`, with the
    seats still held, so the person can try another card without picking again;
  - a successful charge stores the provider's reference on the booking
    (`bookings.payment_reference`);
  - if the booking insert then fails on the one-booking-per-hold constraint, the
    charge is refunded inside the same request. A booking that does not exist must
    never leave a payment behind it.
- `RecordingGateway` is a test double. The app never installs it.

## What it does not do

- No provider. No account, no keys, no SDK, no HTTP calls to anyone.
- No money moves today. With nothing installed a booking is confirmed with
  `payment_reference` empty, and the log line says why. The demo sells tickets
  that are free to hold, and this says so instead of pretending.
- No webhooks, no signature verification, no reconciliation against a provider's
  settlement report.
- No card capture flow: no 3-D Secure or SCA redirect, no saved cards, no
  authorise-then-capture split, no partial refunds, no receipts or invoices.
- One currency, `INR`, hardcoded. Multi-currency is a product decision, not a
  detail to guess.
- Refunds happen only in that failed-insert path. There is no refund route and no
  operator action for one.
- The charge is synchronous inside the request. If the process died between the
  charge and the commit, the money would have moved and the booking would not
  exist; the refund path covers a failed insert, not a dead process. A real
  provider's webhook, or an outbox and a worker, is what closes that.

## What choosing a gateway would need

1. An adapter class implementing the two methods, installed at startup only when
   its keys are present. That is a new file and a few lines in `app/main.py`; the
   booking path does not change.
2. An account in the owner's name, and its keys in the host's environment, never
   in the repository.
3. A decision on the open questions: which provider, whether it can settle in INR
   for this business, who bears the fees, whether a hold should survive a failed
   payment, and what a refund policy says.
4. If the provider confirms asynchronously, a webhook route and a decision about
   what a booking shows while the payment is pending. The seam's statuses are
   `succeeded`, `declined` and `skipped`; a fourth, `pending`, is the change that
   would need care, because a pending payment must not read as a confirmed
   booking.
