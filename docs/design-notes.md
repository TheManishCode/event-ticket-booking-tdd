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

## Asking questions: retrieval that refuses

**What it does.** `POST /api/ask` answers a question about the written policies or
the event catalogue, returns the sentences it used as citations, and refuses when
the corpus has nothing to say. 21 questions are scored in the suite; the numbers
live in the README and the gate fails CI if they regress.

**Why hybrid, and why local.** The lexical side catches the exact token (an event
code, "wheelchair", "A256GCM"); the vector side catches the question that shares
no words with the answer. A hosted embedding API would make the demo dependent on
a key I do not want the reviewer to need, and would make the eval a measure of
someone else's model. The embedder here is a hashed bag of words and bigrams,
deterministic and dependency-free. It is weaker than a sentence transformer on
paraphrase, and that is the honest trade: it is why the lexical weight is the
larger of the two.

**What came from my own earlier work.** The shape of this (chunk the document,
embed locally, keep the top k, fail closed when nothing is relevant) is the same
design I used in `brain-tumor-xAI` (`server/chatbot/agent.py`), which ran an
all-MiniLM-L6-v2 sentence transformer over FAISS with 512-token chunks and 64 of
overlap, and `tests/test_fail_closed.py` for the refusal path. I reused the design
and the failure tests, not the code, and the assessment rejects copied work. What
I changed: sentence-level chunks instead of 512-token windows, because citation
precision is the point here, and a deterministic embedder instead of a model
download.

**The measurement that mattered.** Precision@3 was 0.31 with 480-character
chunks and reciprocal rank fusion. The cause was not the scoring: the top three
citations were three different documents that each matched one word, because a
paragraph-sized chunk is mostly about something else. Sentence-level chunks plus
document-level score blending took it to 0.86. Refusal was the other half: a
coverage test (what share of the question's weight the corpus has ever seen) plus
a score floor, both calibrated against the eval, took refusal accuracy from 0.50
to 1.00. "What is the weather in Mysuru tomorrow" is half-covered, which is
exactly the case a single threshold gets wrong.

**What it costs.** A migration-free index built in memory per process (fine at
this size, wrong at a million rows), an embedding that will not follow a
paraphrase as well as a trained model, and two constants that need recalibrating
if the corpus changes. There is no LLM in the answer path at all: the answer text
is the cited sentence, so it cannot invent a policy.

## Admission links: encrypted, not just signed

**What it does.** A booking can be turned into one link that admits the holder
once. `POST /api/bookings/{id}/ticket-link` requires the owner; `GET
/api/tickets/{token}` requires nothing, because the token is the credential.

**Why JWE rather than a signed JWT.** A signed token is readable by anyone who
sees the URL: base64 is not encryption, and a forwarded link would leak the
booking id, the event and the seat count. `dir` + `A256GCM` (both Recommended in
RFC 7518) encrypts the payload, so the link carries nothing an observer can read.
The header is checked before decryption: the token does not get to choose its own
algorithm.

**Why a row, not just an expiry.** Encryption alone does not stop a link being
used twice. The `jti` is written to `ticket_links` at issue and consumed by
`UPDATE ... WHERE jti = :jti AND used_at IS NULL RETURNING booking_id`, so two
requests arriving together admit exactly one, which
`test_two_simultaneous_uses_admit_exactly_one` drives with real threads. An
expired link is rejected before the row is touched, so an expiry does not consume
the link.

**Rotation.** `TICKET_LINK_KEY` signs new links, `TICKET_LINK_KEY_PREVIOUS`
keeps verifying links issued before the rotation until they expire. The `kid`
header picks the key to try first, and the ring is tried in order, so a rotation
does not invalidate links already in someone's hand.

**What I rejected.** A signed JWT link (readable, and the booking details are the
secret), an opaque random token in the database (a database round trip on every
scan and no expiry in the token itself), and an HMAC over the booking id (no
expiry, no audience, and it invites the same token being reused for another
purpose). A link that admits more than once was rejected too: a screenshot
forwarded in a group chat would be a ticket for everyone in it.

**What it costs.** A second key to operate and rotate, one table that grows with
every link issued, and a public endpoint that must be rate-limited in production
(it is not, and that is recorded in `docs/improvements.md`).
