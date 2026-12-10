# Test report

Captured on 11 December 2026 on the machine the project was built on. The backend
suite needs a PostgreSQL server; locally it starts an embedded one, and in CI it
runs against the `postgres:16` service container through `TEST_DATABASE_URL`.

## Backend

```
$ cd backend && pytest -q
............................................................             [100%]

$ ruff check .
All checks passed!
```

60 tests, all passing. What they cover, by file:

| File | What it proves |
|---|---|
| `test_health.py` | the app boots against a real database and answers `/health` |
| `test_auth.py` | registration, the password floor, login, token identity, role escalation ignored |
| `test_events.py` | admin-only event mutation, unique event codes, search by every filter |
| `test_bookings.py` | ticket bounds, price recorded at booking time, owner-only cancellation, cancel twice refused |
| `test_concurrency.py` | two sessions racing for the last seats: exactly one wins, no oversell |
| `test_security.py` | token type separation, algorithm pinning, expiry, uniform login failures, throttling, headers, CORS, secret guard, log redaction, container and CI checks |
| `test_seed.py` | every demo account in this README can register and sign in through the API |

## Frontend

```
$ cd frontend && npm test -- --run
 ✓ src/components/EventCard.test.tsx (2 tests)
 ✓ src/components/BookingList.test.tsx (2 tests)
 ✓ src/api/client.test.ts (3 tests)
 ✓ src/lib/rules.test.ts (7 tests)
 Test Files  4 passed (4)
      Tests  14 passed (14)

$ npm run build
✓ built in 261ms
```

The component tests cover the states the assessment names: Book disabled when
sold out or already started, and Cancel offered only on a confirmed booking
before the event starts. The client test covers the refresh-and-replay path for
an expired access token.
