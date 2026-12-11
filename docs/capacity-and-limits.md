# What the app does under load, and where the ceiling actually is

This is a record of one measurement, run against the live instance on 11 December
2026, and of what it could not measure. It is not a capacity claim.

## The instrument

`backend/scripts/loadtest.py` applies a stated number of concurrent clients to a
running instance, records every request, and prints percentiles, status codes and
throughput. It stops itself on p95 latency past 3000 ms or an error rate past 5%,
because a run that keeps going after the system has fallen over measures the queue
rather than the app. It registers the accounts it uses, names them with
`--email-prefix`, and prints each address so the rows can be found again.

## What was measured

Event: Community Meetup, 60 seats, free, 16 December.

| Run | Clients asked for | Accounts it could make | Duration | Requests | Status codes | p50 | p95 | p99 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| steady | 10 | 3 | 8.2 s | 66 | 30 x 200, 30 x 201, 6 x 429 | 321 ms | 684 ms | 829 ms |
| steady | 2 | 0 | none | 0 | - | - | - | - |

Both runs ended on the harness's own stop rule, not on a server error. There were
no 5xx responses and no transport errors in either run.

The refusals are the app's own limiter answering, and it answers cleanly:

```
POST /api/auth/register  ->  429, retry-after: 221
```

## Where the ceiling is

The ceiling reached from a single source address is the rate limiter, not the
server. Booking writes are metered at 30 per 60 seconds per caller address, and
registration and sign-in are metered per address and per email. One client spends
the booking budget in about twenty seconds; at three concurrent clients from one
address the run was already being refused.

So the honest statement is: up to the point of refusal the page answered in about
320 ms at the median and 680 ms at p95 with no server errors, and the refusal
itself is a 429 with a Retry-After, which is the design working rather than a
failure.

## What this does not tell you

How many simultaneous buyers the server holds before a person notices a wait. Every
client in a single-source run shares one caller address, and real buyers do not.
Answering that needs load spread across many source addresses, which this harness
does not do; a run from one address measures the limiter and nothing further.

The oversell race (many clients competing for the last few seats) was not staffed
for the same reason: too few accounts could be created from one address to fill the
event down to four seats. Seats sold against seats that existed is therefore
unmeasured, not passed.
