"""Apply a stated load to a running instance and report what it actually did.

This is a measuring instrument, not a benchmark suite. It applies a fixed number
of concurrent clients for a fixed time, records every request's latency, and
prints percentiles plus the throughput it achieved, so the answer to "how much
does this hold" is a number from the running system rather than a guess from the
code.

Three rules it holds itself to, because a load test that is not careful is just
an outage with a graph attached:

- It stops itself. If p95 latency passes --stop-p95-ms, or the error rate passes
  --stop-error-rate, the run ends there and says which rule stopped it. A run that
  keeps going after the system has fallen over measures the queue, not the app.
- It says exactly what it did: concurrency, duration, requests attempted, the
  status codes it saw, and the percentiles. Every number in the output comes from
  a response it received.
- It creates accounts it can name. Every account it registers is prefixed with
  --email-prefix so the rows are identifiable afterwards, and it prints how many
  it made. It never touches an account it did not create.

Scenarios:

  steady  Each client holds a ticket, releases it, and repeats. This is the shape
          of real traffic: bounded work per request, seats returning to inventory.
          It calls hold and release only and never the booking endpoint, so a
          steady run says nothing about buying or about overselling.
  race    Every client tries to book one seat of an event with few seats left, at
          the same moment. What matters is not latency but the count: seats sold
          must never exceed the seats that existed. This is the oversell guarantee
          under many clients rather than two.

Usage, against a host you are allowed to load:

  python scripts/loadtest.py --base-url https://host --event-id <uuid> \\
      --scenario steady --concurrency 20 --duration 60 --email-prefix loadtest+

Registering the clients costs one request each and is not counted in the
measurements; the run reports that setup time separately.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field

# Not derived from the address: the app refuses a password containing the
# account's own email local part, which is the whole point of that check.
PASSWORD = "pressure reading phrase nineteen"


@dataclass
class Samples:
    """Every latency and status this run saw, collected under one lock."""

    latencies_ms: list[float] = field(default_factory=list)
    statuses: dict[int, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    stop: threading.Event = field(default_factory=threading.Event)
    stopped_by: str = ""

    def record(self, status: int, latency_ms: float) -> None:
        with self.lock:
            self.latencies_ms.append(latency_ms)
            self.statuses[status] = self.statuses.get(status, 0) + 1

    def record_error(self, message: str) -> None:
        with self.lock:
            self.errors.append(message)

    def snapshot(self) -> tuple[list[float], dict[int, int], list[str]]:
        with self.lock:
            return list(self.latencies_ms), dict(self.statuses), list(self.errors)


def call(method: str, url: str, *, body: dict | None = None, token: str | None = None, timeout: float = 30.0):
    """One request, returning status and body. Raises only on a transport failure."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("content-type", "application/json")
    if token:
        request.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            parsed = json.loads(payload) if payload else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed


def register(base: str, prefix: str, index: int) -> tuple[str, str] | None:
    """Make one account and return its email and access token, or None."""
    email = f"{prefix}{uuid.uuid4().hex[:12]}-{index}@loadtest.example.com"
    status, _ = call("POST", f"{base}/api/auth/register", body={"email": email, "password": PASSWORD})
    if status not in (200, 201):
        return None
    status, body = call("POST", f"{base}/api/auth/login", body={"email": email, "password": PASSWORD})
    if status != 200 or not body or "access_token" not in body:
        return None
    return email, body["access_token"]


def timed(samples: Samples, method: str, url: str, **kwargs):
    started = time.perf_counter()
    try:
        status, body = call(method, url, **kwargs)
    except Exception as exc:  # noqa: BLE001 - a transport failure is a data point here
        samples.record_error(f"{method} {url}: {type(exc).__name__}")
        samples.record(0, (time.perf_counter() - started) * 1000)
        return 0, None
    samples.record(status, (time.perf_counter() - started) * 1000)
    return status, body


def watch(samples: Samples, *, stop_p95_ms: float, stop_error_rate: float, deadline: float) -> None:
    """The stop rules: latency past the ceiling, too many errors, or time up."""
    while not samples.stop.is_set():
        time.sleep(1.0)
        latencies, statuses, _ = samples.snapshot()
        if time.time() >= deadline:
            samples.stopped_by = "duration reached"
            samples.stop.set()
            return
        if not latencies:
            continue
        recent = latencies[-500:]
        p95 = percentile(recent, 95)
        total = sum(statuses.values())
        bad = sum(count for code, count in statuses.items() if code == 0 or code >= 500 or code == 429)
        if p95 > stop_p95_ms:
            samples.stopped_by = f"p95 {p95:.0f}ms passed the {stop_p95_ms:.0f}ms ceiling"
            samples.stop.set()
        elif total >= 20 and bad / total > stop_error_rate:
            samples.stopped_by = f"error rate {bad / total:.0%} passed {stop_error_rate:.0%}"
            samples.stop.set()


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1)))))
    return ordered[rank]


def steady_worker(base: str, event_id: str, token: str, samples: Samples) -> None:
    """Hold a seat, give it back, repeat. One unit of work, over and over."""
    while not samples.stop.is_set():
        status, hold = timed(
            samples, "POST", f"{base}/api/events/{event_id}/hold", body={"tickets": 1}, token=token
        )
        if status != 201 or not hold or "id" not in hold:
            time.sleep(0.05)
            continue
        timed(samples, "POST", f"{base}/api/holds/{hold['id']}/release", token=token)


def race_worker(base: str, event_id: str, token: str, samples: Samples, start_at: float) -> None:
    """One attempt, fired at the same instant by every client."""
    while time.time() < start_at:
        time.sleep(0.001)
    timed(samples, "POST", f"{base}/api/events/{event_id}/book", body={"tickets": 1}, token=token)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply a stated load and report what happened.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--event-id", required=True)
    parser.add_argument("--scenario", choices=("steady", "race"), default="steady")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=int, default=60, help="seconds of load, steady scenario")
    parser.add_argument("--email-prefix", default="loadtest+")
    parser.add_argument("--stop-p95-ms", type=float, default=3000.0)
    parser.add_argument("--stop-error-rate", type=float, default=0.05)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")

    print(f"preparing {args.concurrency} accounts on {base} (prefix {args.email_prefix})", flush=True)
    setup_started = time.perf_counter()
    clients = []
    for index in range(args.concurrency):
        made = register(base, args.email_prefix, index)
        if made is None:
            print(f"  could not prepare client {index}: registration or sign-in refused", flush=True)
            continue
        clients.append(made)
    setup_seconds = time.perf_counter() - setup_started
    if not clients:
        print("no clients could be prepared; nothing was measured", flush=True)
        return 2
    print(f"prepared {len(clients)} accounts in {setup_seconds:.1f}s", flush=True)
    for email, _token in clients:
        print(f"  account {email}", flush=True)

    samples = Samples()
    deadline = time.time() + (args.duration if args.scenario == "steady" else 60)
    watcher = threading.Thread(
        target=watch,
        args=(samples,),
        kwargs={
            "stop_p95_ms": args.stop_p95_ms,
            "stop_error_rate": args.stop_error_rate,
            "deadline": deadline,
        },
        daemon=True,
    )
    watcher.start()

    started = time.time()
    if args.scenario == "steady":
        threads = [
            threading.Thread(target=steady_worker, args=(base, args.event_id, token, samples), daemon=True)
            for _, token in clients
        ]
    else:
        start_at = time.time() + 2.0
        threads = [
            threading.Thread(
                target=race_worker, args=(base, args.event_id, token, samples, start_at), daemon=True
            )
            for _, token in clients
        ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=max(1.0, deadline - time.time() + 5))
    samples.stop.set()
    elapsed = time.time() - started

    latencies, statuses, errors = samples.snapshot()
    ok = sum(count for code, count in statuses.items() if 200 <= code < 300)
    report = {
        "accounts": [email for email, _token in clients],
        "base_url": base,
        "event_id": args.event_id,
        "scenario": args.scenario,
        "concurrency": len(clients),
        "duration_seconds": round(elapsed, 1),
        "requests": len(latencies),
        "succeeded": ok,
        "statuses": {str(code): count for code, count in sorted(statuses.items())},
        "p50_ms": round(percentile(latencies, 50), 1),
        "p95_ms": round(percentile(latencies, 95), 1),
        "p99_ms": round(percentile(latencies, 99), 1),
        "mean_ms": round(statistics.fmean(latencies), 1) if latencies else 0.0,
        "requests_per_second": round(len(latencies) / elapsed, 2) if elapsed > 0 else 0.0,
        "accounts_created": len(clients),
        "setup_seconds": round(setup_seconds, 1),
        "stopped_by": samples.stopped_by or "duration reached",
        "transport_errors": errors[:5],
    }
    print(json.dumps(report, indent=2))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
        print(f"written to {args.json_out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
