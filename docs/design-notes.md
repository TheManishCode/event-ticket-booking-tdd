# Design notes

Why the code looks the way it does, for the parts where the obvious choice is
the wrong one.

## Layering

`routers` translate HTTP and nothing else. `services` hold the rules: what a
booking means, what may be cancelled, what a hold is. `repositories` are the only
place that talks to SQLAlchemy. `models` are the schema, `schemas` are the wire
contract, `core` is configuration, security, errors and cross-cutting HTTP.

The split earns its keep in one place above all: the seat rules live in the
repository as conditional statements, and the services describe intent. When I
needed a hold that reserves seats without creating a booking, the inventory
guarantee was reused rather than reimplemented, because there was only ever one
implementation of it to reuse.

## No overselling, and why it is a database statement

The naive design reads `seats_available`, decides in Python, then writes. Two
requests interleave between the read and the write and both succeed. Kung and
Robinson described the general problem in 1981 (ACM TODS, "On Optimistic Methods
for Concurrency Control"), and every seat-booking system since has had to pick a
side of it.

This project picks pessimistic-but-cheap: one conditional statement,

```sql
UPDATE events SET seats_available = seats_available - :tickets
WHERE id = :id AND seats_available >= :tickets
```

and a `CHECK (seats_available >= 0)` constraint underneath it. If the update
affects no row, the caller gets a conflict that names what actually went wrong.
The application never holds a lock across a network call, and the guarantee holds
across processes, which an in-process lock would not. `tests/test_concurrency.py`
drives two sessions at the same row; exactly one wins.

## Price at the time of booking

`unit_price` and `total_price` are copied onto the booking. An admin editing the
ticket price afterwards must not rewrite history, and a cancellation must refund
the seats, not the current price. The alternative, computing the total on read,
is less code and quietly wrong the first time a price changes.

## Idempotent booking

`POST /book` accepts an `Idempotency-Key`. A retry with the same key from the
same user returns the original booking instead of taking more seats. The
guarantee is a unique index on `(user_id, idempotency_key)`, so it is enforced
where concurrent retries actually meet, not in a service-layer check that can
race.

## Hold-then-confirm, behind a flag

The research for this project kept pointing at the same pattern in systems that
sell scarce seats under load: BookMyShow blocks seats for a few minutes while the
buyer pays, and Saleor reserves stock against a checkout with an expiry. The kata
does not ask for it, so it is off by default (`HOLD_ENABLED=false`) and the
assessed behaviour is unchanged when it is off.

**What it does.** `POST /api/events/{id}/hold` takes seats out of inventory with
the same conditional update a booking uses, and returns an expiry ten minutes
out. `POST /api/holds/{id}/confirm` turns the hold into a booking at the price
the holder was shown. `POST /api/holds/{id}/release` gives the seats back.
Expired holds give them back too.

**Where expiry is enforced.** In two places, deliberately. Every hold endpoint
expires the holds it can see before it acts, so correctness does not depend on a
scheduler being alive. `scripts/reap_holds.py` sweeps holds nobody comes back to,
so inventory does not stay stuck. A scheduler alone would leave the state wrong
whenever it was down; lazy expiry alone would leave seats stranded until someone
touched that event.

**When I would run it.** When payment or a third-party step sits between choosing
seats and paying for them, and when demand exceeds supply enough that a
checkout-time race matters. That is the case it exists for.

**What it costs.** An extra table, a reaper to operate, and a new class of
question in the UI: what does the user see when their hold expires mid-payment.
The TTL is a product decision, not a technical one: too short and buyers lose
seats while typing card details, too long and inventory sits idle. Ten minutes is
a guess for a demo, and it is a constant in `hold_service.py` so it is easy to
change.

## What I rejected

- **Optimistic locking with a version column.** Correct, but it turns every
  conflict into a retry loop in the client and the error a user sees becomes
  "try again" instead of "three seats left".
- **A queue in front of booking** (the Queue-it pattern). Right for a ticket
  drop with a million waiting buyers, absurd for this kata: it moves the problem
  into operating a queue.
- **A separate reservations service.** The pattern the research describes at
  scale, and it would double the surface area here for no gain.
- **Storing the JWT in `localStorage`.** Convenient, and it hands the token to
  any script on the origin. The token lives in memory; a reload costs a sign-in.
- **A shared rate-limit store.** Correct at more than one container, and a new
  dependency and failure mode for a single-container kata. Recorded in
  `docs/improvements.md` rather than half-built.
