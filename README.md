# Event Ticket Booking System

A TDD kata submission for the Incubyte Software Craftsperson Apprenticeship: a
FastAPI + PostgreSQL API and a React SPA for browsing events, booking seats and
managing events as an administrator.

Built test-first. Every feature lands as a failing test commit followed by the
implementation that makes it pass, so the history reads as the work happened.

## What it does

- Register and sign in; the API issues a 15-minute access token and a refresh token.
- Browse upcoming events, search by name, venue, category, date range or price range.
- Book a number of tickets for an event. Seats decrease atomically, so two people
  booking the last seat at the same instant cannot oversell it.
- See your bookings and cancel one before the event starts; the seats go back.
- Ask a question in plain English ("how long do you hold seats for?", "when is the
  craft conference?"). The answer cites the policy sentence or the event row it
  came from, and the app says it does not know rather than guessing.
- Issue a single-use admission link for a booking: encrypted, expires, and
  admitted exactly once.
- As an administrator: create events, update them, add seats, delete an event that
  has no bookings.

The business rules the assessment lists are enforced in the database where they
can be, not only in the service layer: a unique event code, a non-negative seat
count, a booking that cannot be cancelled twice, and a unique idempotency key per
user so a retried booking does not take a second set of seats.

## Stack

| Layer | Choice |
|---|---|
| API | FastAPI, SQLAlchemy 2.0, Alembic |
| Database | PostgreSQL 16 |
| Auth | JWT (PyJWT), Argon2id password hashing |
| Admission links | JWE `dir` + `A256GCM` (jwcrypto) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS |
| Tests | pytest against a real PostgreSQL, Vitest + Testing Library |

## Running it

### Everything in containers

```bash
docker compose up --build
```

One command starts three services: PostgreSQL, the API, and an nginx container
serving the built SPA and proxying `/api` to the API. The API applies migrations
and seeds the demo accounts and events on start, and the SPA waits for the API to
report healthy.

- App: http://localhost:5173
- App and API on one origin: http://localhost:8000 (OpenAPI at `/docs`)

The API image also contains the built SPA, so the same image can serve the whole
app on a single origin. That is how it is deployed: one web service, no static
site and no second hostname. The browser then treats the session cookie as
first-party, which matters because Safari blocks third-party cookies outright and
a visitor there would be signed out on every reload. In that setup the API process
serves the hashed assets, answers a client-side route such as `/bookings` with
`index.html`, and still answers an unknown `/api/...` path with a JSON 404 rather
than the app shell. Locally, `docker compose` keeps nginx in front, and the Vite
dev server proxies `/api`, so all three arrangements are one origin to the
browser.

`JWT_SECRET` and the demo passwords in `docker-compose.yml` are local development
values. Change them before running this anywhere shared; the API refuses to start
in production with the placeholder secret.

### From a clean clone on Windows

The container path is the short one: Docker Desktop brings PostgreSQL, the API
and the built SPA up together, and nothing else has to be installed.

What you need first:

- **Docker Desktop 4.x** with Compose v2. Check it with `docker compose version`;
  it should print `Docker Compose version v2.x`. The old `docker-compose` binary
  (v1) is not what these steps use. Start Docker Desktop and wait for the whale
  icon to stop animating before you run anything.
- **Git for Windows**. Check with `git --version`.
- Windows 10 version 2004 or newer, or Windows 11: Docker Desktop needs the WSL2
  backend on both.

Then, in PowerShell or Git Bash:

1. `git clone https://github.com/TheManishCode/event-ticket-booking-tdd.git`
2. `cd event-ticket-booking-tdd`
3. `SEED_ADMIN_PASSWORD='pick-a-long-one' docker compose up --build`
   The first run pulls four images (postgres:16, python:3.12-slim, node:22-alpine,
   nginx:1.27-alpine) and builds the API and SPA images, so give it a few minutes.
   Leave the window open; it prints the container logs.
4. Wait for `Application startup complete` in the logs, then open
   <http://localhost:5173>. The API applies migrations and seeds the demo
   accounts and events on start, so the events page has content on the first
   load.
5. Sign in at <http://localhost:5173/login>. The seed creates the buyer
   `asha@kata.dev` / `user-password-123` for you. The administrator is yours to
   name: pass `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` (15 characters or more)
   on the `docker compose up` line, and the seed creates that account. There is no
   default administrator password in this repository. Without it you still get the
   buyer and a working storefront, but no administrator and therefore no demo
   events, because every event needs an owner: the seed says so in the API log.
6. `docker compose down` stops it and keeps the database; `docker compose down -v`
   also throws the database away, so the next start seeds a fresh one.

Two things that catch people on Windows:

- **Port 5432 already in use.** A PostgreSQL installed on Windows usually holds
  it, and compose then refuses to start the `db` service. Either stop that service,
  or change the published port in `docker-compose.yml` from `"5432:5432"` to
  `"5433:5432"`. Nothing else needs to change: the API reaches the database over
  the compose network at `db:5432`, not through the published port.
- **Ports 8000 and 5173 must also be free.** If something else owns them, change
  the left-hand side of the matching `ports:` entry the same way.

The `Makefile` targets are shortcuts for Linux and macOS; on Windows use the
`docker compose` commands directly.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| User | `asha@kata.dev` | `user-password-123` |
| Administrator | whatever you set in `SEED_ADMIN_EMAIL` | whatever you set in `SEED_ADMIN_PASSWORD` |

The buyer is a development fixture in `backend/scripts/seed.py`. The
administrator is created only from the environment, because a password that is
written in a public repository is not a password.

The seed never re-sets the password of an account that already exists, so a
database that predates a password change keeps the old one and the documented
password stops working. When that happens the seed says so at startup instead of
leaving you with a login that looks broken: it logs `seed_password_mismatch` with
the account, and the summary line reads `<email>=password_mismatch`. Delete that
account so the seed recreates it, or set its password back to the documented one.
The stored password is never overwritten, because someone may have changed it on
purpose.

The seed runs on every container start, so it gates itself: outside
`ENVIRONMENT=development` it writes nothing at all, and without
`SEED_ADMIN_PASSWORD` it creates no administrator and says so in the logs. The
same setting turns off `/docs`, `/redoc` and `/openapi.json`, so a deployed API
does not publish a map of its own routes. Override the buyer with
`SEED_USER_EMAIL` and `SEED_USER_PASSWORD`, and never reuse these values
anywhere real.

### Demonstration settings

One setting exists only so a demonstration can be demonstrated. It is off unless
it is set, and it has no place on a real deployment:

| Variable | Default | What it does |
|---|---|---|
| `DEMO_ONLY_LOG_MAIL_BODIES` | unset, so off | Writes the full body of every outgoing message, password reset links included, to the log. |

It exists because the app has no mail provider. The logging backend writes the
recipient and the subject and deliberately not the body, and a reset token is
stored only as a digest, so on a host with no provider nobody can complete a
password reset, including the person it is for. With this set, the link appears
in the log and the flow can be finished by hand.

The hard rule: production will not boot with it set. With
`ENVIRONMENT=production` the app refuses to start and the refusal names this
setting, so a forgotten switch is a failed deploy rather than a quiet hole. When
it is on, startup logs a warning saying what it means: anyone who can read those
logs can reset any account. Set it on the demonstration service and nowhere
else, and treat that service's logs as a mailbox.

### Without containers

Use this route if you would rather run the pieces directly. It needs
**Python 3.10 or newer** (the container uses 3.12) and **Node 20.19 or newer, or
22.12 or newer** (Vite 8 refuses to start below that; the container uses Node 22).

Start a PostgreSQL 16 first; the API and its tests both talk to a real server.

```bash
docker run --rm -d --name kata-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=booking -p 5432:5432 postgres:16
```

Then:

```bash
# API
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/booking"
# 32 bytes, base64url: python -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip('='))"
export TICKET_LINK_KEY="<the value you just printed>"
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --reload

# Frontend
cd frontend
npm install
npm run dev
```

On Windows those `export` lines are PowerShell, not cmd: use
`$env:DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/booking"`
and the same shape for `TICKET_LINK_KEY`. In Git Bash the `export` form works as
written.

The Vite dev server proxies `/api` to `http://localhost:8000`, so the browser
talks to one origin in development.

## Running the tests

The backend suite talks to a real PostgreSQL server, not SQLite and not an
in-memory substitute, because the seat-inventory guarantees depend on real
transaction and constraint behaviour. **The tests need a Postgres URL**: set
`TEST_DATABASE_URL` and the suite uses it.

```bash
cd backend
export TEST_DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/booking_test"
pytest -q
```

If `TEST_DATABASE_URL` is not set, the suite starts a throwaway embedded
PostgreSQL 16 through the `pgserver` package, so `pytest -q` works with no
database running. CI sets the URL to the `postgres:16` service container.

```bash
cd frontend
npm test -- --run     # Vitest
npm run build         # type-check and production build
```

The full output is in [`docs/test-report.md`](docs/test-report.md).

## Screenshots

Every shot below was taken against a freshly seeded database, at 1280 wide and
at 360 wide, and looked at before it was committed. Desktop first:

| Events | Search and filters |
|---|---|
| ![Event list](docs/screenshots/01-events.png) | ![Filters](docs/screenshots/02-filters.png) |

| Nothing matches | Questions about booking |
|---|---|
| ![Empty search](docs/screenshots/03-empty.png) | ![Ask panel](docs/screenshots/04-ask.png) |

| Booking, step 1 | Booking, step 2 with the running total |
|---|---|
| ![Booking dialog step 1](docs/screenshots/05-dialog-step1.png) | ![Booking dialog step 2](docs/screenshots/06-dialog-step2.png) |

| My bookings | Cancelling asks first |
|---|---|
| ![My bookings](docs/screenshots/07-bookings.png) | ![Confirm cancel](docs/screenshots/08-confirm-cancel.png) |

| An admission link | The same link after it is used |
|---|---|
| ![Ticket](docs/screenshots/09-ticket.png) | ![Ticket used](docs/screenshots/10-ticket-used.png) |

| Loading | A failed request |
|---|---|
| ![Loading](docs/screenshots/16-loading.png) | ![Error state](docs/screenshots/17-error.png) |

| Administration | Editing an event | After saving |
|---|---|---|
| ![Admin](docs/screenshots/18-admin.png) | ![Edit event](docs/screenshots/19-admin-edit.png) | ![Saved](docs/screenshots/20-admin-saved.png) |

| Sign in | Create an account | Signing in |
|---|---|---|
| ![Sign in](docs/screenshots/21-sign-in.png) | ![Register](docs/screenshots/22-register.png) | ![Filled](docs/screenshots/23-sign-in-filled.png) |

The same screens at 360px:

| Events | Nothing matches |
|---|---|
| ![Events at 360](docs/screenshots/11-events-360.png) | ![Empty at 360](docs/screenshots/12-empty-360.png) |

| Booking, step 1 | Booking, step 2 |
|---|---|
| ![Dialog at 360](docs/screenshots/13-dialog-360.png) | ![Dialog step 2 at 360](docs/screenshots/14-dialog-360-review.png) |

| My bookings at 360 |
|---|
| ![Bookings at 360](docs/screenshots/15-bookings-360.png) |

## How the hard parts work

**No overselling.** Booking is one conditional statement,
`UPDATE events SET seats_available = seats_available - :tickets WHERE id = :id AND seats_available >= :tickets`,
inside a transaction. If it updates no row, the booking fails with a clear
conflict. A `CHECK (seats_available >= 0)` constraint sits underneath as a second
line of defence. `tests/test_concurrency.py` drives two real sessions at the same
row and asserts one wins.

**Price at the time of booking.** `unit_price` and `total_price` are stored on
the booking. Editing an event's price later does not rewrite what someone already
paid.

**Idempotent booking.** `POST /api/events/{id}/book` accepts an `Idempotency-Key`
header; the same key from the same user returns the original booking. A unique
index on `(user_id, idempotency_key)` makes that a database guarantee.

**Sessions.** Access tokens last 15 minutes and carry a `type` claim; refresh
tokens are a different type and are rejected if presented as bearer credentials.
The frontend keeps the access token in memory only and refreshes silently before
it expires.

## Security

The API sets hardening headers on every response (nosniff, frame denial, no-referrer,
a permissions policy and a CSP), answers auth failures identically whether the
email exists or not, throttles sign-in attempts per address and per email with
`Retry-After`, pins the JWT algorithm, requires the standard claims, refuses to
start in production with a placeholder signing secret, and runs the container as
an unprivileged user. CI runs `pip-audit` and `npm audit` alongside the tests.

Decisions, tradeoffs and everything deliberately deferred are in
[`docs/improvements.md`](docs/improvements.md), which also separates the items
that would matter in a production version from the ones that are only interesting.

## Optional: hold-then-confirm reservations

The assessed booking flow is unchanged by default. A hold-then-confirm flow is
available behind a flag, because it is the pattern real seat-selling systems use
when payment sits between choosing a seat and paying for it:

```bash
HOLD_ENABLED=true docker compose up --build
```

With the flag on, `POST /api/events/{id}/hold` reserves seats for ten minutes,
`POST /api/holds/{id}/confirm` turns the hold into a booking at the price the
holder was shown, and `POST /api/holds/{id}/release` gives the seats back. Expiry
is enforced on every hold endpoint and swept by `python -m scripts.reap_holds`.
The reasoning, the cost and when I would run it are in
[`docs/design-notes.md`](docs/design-notes.md).

## Payments: a simulated provider, on purpose

There is no live gateway here, and that is a decision rather than an omission.
Taking real money needs a merchant account in the owner's name, and in India
Stripe is invite-only while Razorpay needs KYC and business documents before live
mode. None of that belongs in a public demo, so the app runs a simulated provider
behind the same seam a real one would use.

`PAYMENT_PROVIDER=simulated` (the default) installs it; `PAYMENT_PROVIDER=none`
leaves the seam empty, and a booking then carries no payment reference and says
plainly that nothing was charged. The code path is the real one either way: the
charge is a separate step after the hold, it can be declined, and a decline
leaves the seats held so the buyer can try another card.

The outcome is decided by the card, never at random, so a demo is repeatable:

| card | what happens |
| --- | --- |
| 4242 4242 4242 4242 | pays |
| 4000 0000 0000 0002 | declined |
| 4000 0000 0000 9995 | not enough funds |
| 4000 0000 0000 0069 | expired |

Every reference it returns is stamped `SIMULATED-`, so nothing downstream can
mistake a demo charge for money, and the checkout dialog says so on the page.

A payment is not finished when the charge returns; a provider also calls back.
`POST /api/payments/webhook` verifies an HMAC-SHA256 signature over the raw body
in the `X-Simulated-Signature` header (`t=<unix>,v1=<hex>`, the same shape Stripe
uses), rejects anything older than five minutes, and keys each event on the
provider's own id so a retry is a no-op. To drive the whole loop locally:

```bash
cd backend
python -m app.scripts.send_simulated_webhook --booking <booking-id> --repeat
```

The signing key is `PAYMENT_WEBHOOK_SECRET`, which defaults to a demo value
because it protects an endpoint that moves no money. A real provider's secret
belongs in the environment, never in the repository.

What changes when a real provider is used: one adapter implementing `charge` and
`refund` behind the same `Gateway` protocol in `app/services/payments.py`, keys in
the environment, and the webhook route pointed at the provider's signing scheme.
Nothing on the booking path changes.

## Asking the app a question

`POST /api/ask` answers questions about the written policies and the event
catalogue with citations, and refuses when the corpus does not cover the
question. Retrieval is hybrid: tf-idf over stemmed terms plus a deterministic
local embedding, blended per sentence and per document. Documents are indexed at
sentence level, so a citation points at the rule that answers rather than the
paragraph around it.

There is no hosted model and no API key: the embedding is computed locally and
deterministically, which keeps the demo runnable offline and keeps the test
suite honest. The quality tradeoff is written down in
[`docs/design-notes.md`](docs/design-notes.md).

The eval is a gate, not a script someone remembers to run. `tests/test_retrieval.py`
runs 21 questions in the normal suite and fails CI if precision@3 drops below
0.80, refusal accuracy below 0.90, or any answer comes back without a citation.
Current numbers: **precision@3 0.86, refusal accuracy 1.00, every answer cited**.

## Admission links

`POST /api/bookings/{id}/ticket-link` mints one link for one booking;
`GET /api/tickets/{token}` redeems it without a session, because the token is the
credential.

The token is a JWE, not a signed JWT: `dir` key management with `A256GCM`
content encryption, both Recommended by RFC 7518, so the booking id and seat
count are encrypted in the URL rather than readable by anyone who sees it. The
`jti` claim is written to a `ticket_links` row when the link is issued and
consumed by one conditional `UPDATE`, so a forwarded link is admitted once.
Tampering, an unknown key, expiry and replay each have their own test, and key
rotation works through `TICKET_LINK_KEY_PREVIOUS`.

## Layout

```
backend/
  app/            routers, services, repositories, models, schemas, core
  alembic/        migrations
  scripts/seed.py demo accounts and events
  tests/          pytest suite against real PostgreSQL
frontend/
  app/retrieval/  chunker, local embedder, policy corpus, hybrid search
  src/api/        typed client and the refresh-and-retry path
  src/lib/        booking rules shared by the components
  src/components/ event card, booking dialog, booking list
  src/pages/      events, bookings, sign in, register, admin
docs/             test report, design notes, improvement log, screenshots
prompts/          the AI sessions used on this assessment
```

## My AI Usage

I used an AI assistant (Claude, through a coding-agent harness) throughout this
assessment, and every commit it contributed to carries that in the history.

**How I used it.** I gave it the assessment and the business rules and worked
feature by feature: it wrote the failing test, then the implementation, then I
read both. The backend was driven this way end to end: schema and migrations,
auth, event administration, bookings with the concurrency guarantees, then a
security pass against OWASP ASVS, the OWASP API Top 10, RFC 8725 for the JWT
handling, NIST SP 800-63B for password rules and RFC 9106 for the Argon2id
parameters. The frontend was the same loop: rules and component states first,
then the pages.

**Where it helped most.** Boilerplate I would have written slowly and
inconsistently: Alembic wiring, the Docker and CI plumbing, the Tailwind layout,
and the long tail of tests around edge cases I might have skipped under time
pressure. It was also good at holding a checklist, which is why the security pass
exists at all.

**Where I had to push back.** Its first concurrency design was an
application-level check-then-write, which would have oversold under two
processes; the fix was a conditional `UPDATE` and a database constraint. It
seeded demo accounts with `@kata.local`, which its own email validation rejects,
so the documented logins could not work until I caught it by signing in. And it
tended to reach for the newest library rather than the one the assessment asked
for.

**What I think about it.** It compresses the distance between an idea and
working code, which is most of the value. It does not remove the need to read
what it wrote: the two real bugs above were both plausible-looking code that
tests did not catch until someone tried the actual path. The habit that made this
work was making it write the test first and then explaining the result back to me
in plain terms, so I could disagree before the code spread.

The sessions themselves are in [`prompts/`](prompts/).
