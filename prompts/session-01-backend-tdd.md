# Session 1: backend, test-first

Recorded from the assistant's own session logs. The planning discussion that
produced the build plan is not in this file; it lives in the project's planning
document and was not part of the coding session.

## Instruction

Build the Event Ticket Booking System kata end to end. Stack fixed: FastAPI,
PostgreSQL in Docker, real TDD with visible red-green-refactor commits, a fresh
repository whose first commit is after the assessment arrived, a README with
setup steps, screenshots and a test report, and a `prompts/` folder. Report each
milestone as it lands.

Constraints given: never invent experience or credentials; ask before any
credential on a signed-out site; no commit trailers.

## Output, in the order it happened

1. Repository skeleton, `.gitignore`, backend package layout.
2. `test: health endpoint contract and a real-database test harness` then
   `feat: application factory, settings, database session and error envelope`.
   The harness starts a real PostgreSQL and isolates every test by truncating
   tables, because the kata's seat guarantees depend on real transaction
   behaviour.
3. `test: registration, login and bearer-token identity` then
   `feat: registration, login and bearer-token identity`.
4. `test: event administration, listing and search behaviour` then
   `feat: event administration, listing and search with database-enforced
   invariants`. Unique event code and non-negative seats became database
   constraints rather than service-layer checks.
5. `test: booking, cancellation and the two concurrency races` then
   `feat: booking, cancellation and the seat inventory guards`. Booking is a
   conditional `UPDATE` so two racing sessions cannot oversell; cancellation is a
   conditional status change so a booking cannot be cancelled twice.
6. `chore: migration, container setup, CI workflow, seed script and prompts
   placeholder`, then `chore: lint configuration for FastAPI dependency defaults`.

Reported at this point: 36 backend tests passing against PostgreSQL 16, lint
clean.

## What the session got wrong, and what caught it

The first concurrency design checked seats in the service layer and then wrote.
Two sessions could both pass the check. The fix was the conditional update plus a
`CHECK` constraint, and the test that proves it drives two real sessions at the
same row.
