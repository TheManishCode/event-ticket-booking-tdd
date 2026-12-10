# Test report

Captured on 11 December 2026 on the machine the project was built on. The backend
suite needs a PostgreSQL server; locally it starts an embedded one, and in CI it
runs against the `postgres:16` service container through `TEST_DATABASE_URL`.

## Backend

```
$ cd backend && pytest -q
265 passed

$ ruff check .
All checks passed!
```

265 tests. What they cover, by file:

| File | Tests | What it proves |
|---|---|---|
| `test_health.py` | 1 | the app boots against a real database and answers `/health` |
| `test_auth.py` | 8 | registration, the password floor, login, token identity, role escalation ignored |
| `test_events.py` | 12 | admin-only event mutation, unique event codes, search by every filter |
| `test_bookings.py` | 20 | ticket bounds, price recorded at booking time, owner-only cancellation, cancel twice refused |
| `test_concurrency.py` | 3 | two sessions racing for the last seats: exactly one wins, no oversell |
| `test_hold_races.py` | 3 | twenty simultaneous confirms of one hold yield exactly one booking over five rounds, a confirm and a release racing each other produce exactly one winner over six rounds, and an expired hold returns its seats on a plain read |
| `test_reaper.py` | 3 | the scheduler returns the seat of an expired hold nobody read about, its background thread ticks on its own, and two reapers overlapping return the seat once |
| `test_holds.py` | 9 | a hold reserves seats without selling them, expires, is released by the next booking, and keeps the last seat from a second buyer until it does |
| `test_ticket_links.py` | 18 | a link is single-use, tamper-evident and expiring, reading it never spends it, and a cancelled booking or a started event is refused at the door without spending the link, and a link is not minted at all once the event has started |
| `test_public_rate_limit.py` | 10 | each public endpoint has its own per-address budget and answers 429 with `Retry-After` |
| `test_capacity_and_caps.py` | 9 | cancelling, an expired hold and a released hold return seats without touching the total; an administrator adding seats is the one path that raises it; one account cannot book past the per-event ceiling, live holds count towards it, and the booking endpoint is metered per caller |
| `test_deployment_guards.py` | 6 | the seed writes nothing outside development, creates no administrator without an operator password, the demo buyer is still seeded without an operator secret and can sign in, and the API docs routes do not exist in production |
| `test_ask_api.py` | 4 | the answer endpoint refuses off-topic questions and cites the policy it used |
| `test_retrieval.py` | 10 | the retrieval evaluation: 21 questions, precision@3 and refusal accuracy, and no policy answer names an internal flag |
| `test_index_cache.py` | 3 | one index build per unchanged catalogue, a rebuild on a new event and on a seat change |
| `test_security.py` | 24 | token type separation, algorithm pinning, expiry, uniform login failures, throttling, headers, CORS, secret guard, log redaction, container and CI checks |
| `test_sessions.py` | 10 | tokens carry their session id, logout ends the access token at once, logout works from the refresh token alone, one device signing out leaves another signed in, a rotated refresh token works once, a replay is refused and ends the session, rotation extends the refresh life, a token with no session id is refused, the refresh cookie carries HttpOnly, a /api/auth path, SameSite=Lax and no Domain, and it is Secure once the environment is production |
| `test_availability_invariant.py` | 11 | every path that moves seats leaves `available + held + booked == total`, and an autouse fixture checks every event after every test in the suite |
| `test_spa_serving.py` | 13 | one origin: the app is served at the root and on client-side routes, assets keep their content type, an API route still wins, an unknown API path answers JSON, a traversal is refused, no build means no page, `/health` reaches the health handler instead of the shell, a hold route answers as the API, `/docs`, `/redoc` and `/openapi.json` are absent rather than answered by the shell once the docs are closed, and a client that did not ask for HTML is not handed a page |
| `test_reconciliation.py` | 4 | a stored seat count that no longer matches its holds and bookings is reported with its numbers, the check corrects nothing, and the app runs it at startup |
| `test_dockerfile.py` | 3 | every COPY source exists in the build context, the image builds the SPA itself, and compose builds that Dockerfile from the repository root |
| `test_login_throttle.py` | 5 | eleven wrong passwords do not lock the account, the correct password still signs in after forty failures from one address, a correct password is never reported as incorrect, a refusal names the wait and the header carries the same number, and the account itself is never the key a refusal is built from |
| `test_password_reset.py` | 7 | an unknown address gets the same answer as a known one and no mail, the owner gets a link and can set a new password, a link works once, an expired or made-up link is refused, a reset ends a session captured before it, and a short new password is refused by field |
| `test_registration_enumeration.py` | 6 | an existing address answers exactly as a new one does, the owner is told by mail and nobody else is, a new address gets no such message, an attempt never changes the existing password, the answer does not depend on the case of the address, and both paths do the same expensive work |
| `test_event_format.py` | 6 | an event is in person unless it says otherwise, an online event needs no venue and keeps its link, each of the three place rules refuses by field name, and an event cannot be turned online without a link |
| `test_retime_command.py` | 4 | the one-off retime moves a demo event to its evening slot with its seats untouched, changes nothing on a second run, rolls a stale date forward, and never touches an event that is not one of the six |
| `test_input_validation.py` | 9 | a field of only spaces is required, text is stored trimmed, a start time in the past is refused on create and on update, a blank search filter is not a filter, and an email pasted with spaces still signs in |
| `test_validation_errors.py` | 3 | a rejected payload uses the same envelope as every other error, names each bad field in plain words, says when a field is required, and its message agrees with how many fields are wrong |
| `test_event_timezone.py` | 4 | an event without a zone gets India's, an event keeps the zone it names, an unknown zone is refused by name, and the zone can be changed on an existing event |
| `test_admin_actions.py` | 12 | a customer cannot cancel after the start, an administrator can and the seat returns, the action names the administrator and records whether the event had started, a customer calling the admin endpoint is refused, a second cancel returns the seats once, a broken count is repaired and logged, a consistent event needs no repair, a repair refuses when the rows contradict each other with a message that says which direction and by how much, the booking list answers what happened to each booking, a customer cancel is not attributed to an administrator, and the list is admin-only |
| `test_seed.py` | 8 | every demo account in this README can register and sign in through the API, a fresh seed reports which accounts it created, a second run reports them kept, an existing account whose password differs from the documented one is reported with its email and left alone rather than silently reset, the same for the administrator, a matching password raises no warning, and every seeded event starts at 19:30 in the venues' timezone rather than at whatever hour the seed ran, and an existing demo event placed at the wrong hour is retimed without touching its seats |

## Frontend

```
$ cd frontend && npm test -- --run
 Test Files  14 passed (14)
      Tests  76 passed (76)

$ npm run build
✓ built in 261ms
```

The component tests cover the states the assessment names: Book disabled when
sold out or already started, and Cancel offered only on a confirmed booking
before the event starts. They also cover the states a reviewer drives by hand:
the two-step dialog and its running total, the empty result, the failed request,
the confirm-before-cancel dialog, the ticket page before and after the link is
used, the URL carrying the search and the filters, and the pause in typing before
a search fires. `theme.test.ts` fails the build if a component asks for a colour
that the theme does not define, which is how a white-on-white button got caught.

The frontend is two TypeScript projects, and `npm run build` (`tsc -b && vite
build`) checks both. App source keeps `types: ["vite/client"]`, so a page cannot
import a node built-in and ship it; `tsconfig.test.json` adds node types for the
tests that legitimately read the filesystem, such as the theme check. This split
exists because a test that used `node:fs` passed under Vitest, which does not
typecheck, and failed the build that CI and the frontend image both run.

`src/a11y.test.tsx` runs axe over the event card, the booking dialog and the
empty events page, and includes one deliberately broken case so the suite proves
the check can fail.

## Continuous integration

The last run on GitHub Actions was on `9e6b3be6f0df93d768c46fe3bd0b6aea4e7a87b3`:
[run 48628843813](https://github.com/TheManishCode/event-ticket-booking-tdd/actions/runs/48628843813),
conclusion success. It runs the backend suite against `postgres:16`, ruff, the
frontend tests, the production build, `pip-audit`, `npm audit` and the Docker
cold start the README describes.

The commits after that sha (the theme fix and the copy fixes in the screenshots
below) are tested locally with the numbers above and have not been through a CI
run of their own yet. The run above is the one to read; a newer run supersedes it
once it is green.
