# What one load run measured, and where the ceiling actually is

This records a single measurement against the live instance on 11 December 2026
and, more importantly, what it did not measure. It is not a capacity claim.

## What the harness actually exercises

`backend/scripts/loadtest.py` has two scenarios and they call different endpoints.

- `steady` calls `POST /api/events/{id}/hold` and `POST /api/holds/{id}/release`,
  in a loop. It never calls the booking endpoint. So a steady run measures hold
  and release contention, not buying.
- `race` calls `POST /api/events/{id}/book` from every client at once, which is
  where the oversell guarantee lives.

That distinction matters: a steady run says nothing about bookings, and a report
that describes hold traffic as booking traffic is wrong.

## What was measured

Event: Community Meetup, 60 seats, free, 16 December. Two steady runs.

| Run | Clients asked for | Accounts created | Duration | Requests | Status codes | p50 | p95 | p99 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| steady | 10 | 10 | 8.2 s | 66 | 30 x 200, 30 x 201, 6 x 429 | 321 ms | 684 ms | 829 ms |
| steady | 2 | 0 | none | 0 | - | - | - | - |

Ten accounts were created across the two runs, in two batches of five, all
matching `loadtest+<hex>-<n>@loadtest.example.com`. The first run's report file
counted three, because three is how many the harness could sign in and use; the
database had ten.

Both runs ended on the harness's own stop rule. There were no 5xx responses and no
transport errors.

The refusals are the app's own limiter answering, and it answers cleanly:

```
POST /api/auth/register  ->  429, retry-after: 221
```

## Where the ceiling is

From a single source address, the ceiling is the rate limiter, not the server. The
hold and release endpoints are metered at 30 requests per 60 seconds per caller
address, and registration and sign-in are metered per address and per email, which
is why only ten accounts could be made from one address. At three concurrent
clients the hold traffic was already being refused.

Up to the point of refusal the page answered in about 320 ms at the median and
680 ms at p95, with no server errors, and the refusal was a 429 carrying a
Retry-After. That is the design working, not a failure.

## What this does not tell you

- How many simultaneous buyers the server holds before a person notices a wait.
  Every client in a single-source run shares one caller address, and real buyers do
  not. That needs load spread across many addresses.
- Whether the app can oversell. No booking request was made at all, so seats sold
  against seats that existed is unmeasured here, not passed.
