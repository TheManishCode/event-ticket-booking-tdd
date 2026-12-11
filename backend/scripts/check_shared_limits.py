"""Ask the running app whether its budgets are real, from outside the process.

Every budget in this project has been green in the test suite and broken on the
host, twice, for the same two reasons: no test inside one process can see a
budget that two processes do not share, and no test that reuses one session can
see a row that was only flushed and then rolled back. Both faults are invisible
to pytest and obvious to this.

So it asks the app that is running, on a fresh connection for every request,
because a row that is not committed is invisible to the next connection and a
counter held in memory is invisible to the other worker. Run it against the app
started with two workers: with one worker it still catches the uncommitted row,
and with two it also catches a counter kept in process memory.

It writes nothing but counter rows: every address it asks for has no account, so
no message is sent and no account is created.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass

# Not a real caller, and not one of the ranges the app treats as an edge, so the
# app keys on it. Each check uses its own, so one check cannot spend another's.
CALLER_CALLER_BUDGET = "198.51.100.7"
CALLER_ADDRESS_BUDGET = "198.51.100.8"
CALLER_SIGN_IN = "198.51.100.9"


@dataclass
class Answer:
    status: int
    retry_after: str | None


def call(base_url: str, path: str, body: dict, caller: str) -> Answer:
    """One request on its own connection: no keep-alive, no shared session."""
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Forwarded-For": caller},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return Answer(response.status, response.headers.get("Retry-After"))
    except urllib.error.HTTPError as error:
        return Answer(error.code, error.headers.get("Retry-After"))


def _fail(message: str) -> None:
    raise SystemExit(f"::error::{message}")


def check_a_budget_of(base_url: str, name: str, answers: list[Answer], allowed: int) -> None:
    """The first `allowed` answers pass and every one after that is refused with a wait."""
    statuses = [answer.status for answer in answers]
    if statuses[:allowed] != [202] * allowed:
        _fail(f"{name}: the first {allowed} should have been accepted, got {statuses[:allowed]}")
    refused = answers[allowed:]
    if not refused:
        _fail(f"{name}: nothing was refused, so the budget is not there at all")
    if any(answer.status != 429 for answer in refused):
        _fail(
            f"{name}: expected every answer after the {allowed}th to be 429, got "
            f"{[answer.status for answer in refused]}"
        )
    if any(not answer.retry_after for answer in refused):
        _fail(f"{name}: a 429 with no Retry-After does not say how long to wait")


def check_reset_caller_budget(base_url: str, allowed: int) -> int:
    answers = [
        call(
            base_url,
            "/api/auth/password-reset/request",
            {"email": f"check-caller-{index}@kata.dev"},
            CALLER_CALLER_BUDGET,
        )
        for index in range(allowed + 20)
    ]
    check_a_budget_of(base_url, "reset per caller", answers, allowed)
    print(f"reset per caller: {allowed} accepted, the rest refused with a wait")
    return allowed


def check_reset_address_budget(base_url: str, allowed: int) -> int:
    answers = [
        call(
            base_url,
            "/api/auth/password-reset/request",
            {"email": "check-address@kata.dev"},
            CALLER_ADDRESS_BUDGET,
        )
        for _ in range(allowed + 1)
    ]
    check_a_budget_of(base_url, "reset per address", answers, allowed)
    print(f"reset per address: {allowed} accepted, the rest refused with a wait")
    return allowed


def check_sign_in_budget(base_url: str, allowed: int) -> int:
    answers = [
        call(
            base_url,
            "/api/auth/login",
            {"email": f"check-signin-{index}@kata.dev", "password": "not the password"},
            CALLER_SIGN_IN,
        )
        for index in range(allowed + 5)
    ]
    statuses = [answer.status for answer in answers]
    if statuses[:allowed] != [401] * allowed:
        _fail(f"sign-in: the first {allowed} failures should have been 401, got {statuses[:allowed]}")
    if any(status != 429 for status in statuses[allowed:]):
        _fail(f"sign-in: expected 429 after {allowed} failures, got {statuses[allowed:]}")
    print(f"sign-in per caller: {allowed} failures answered 401, the rest 429")
    return allowed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000", help="the running app")
    parser.add_argument("--reset-caller-limit", type=int, default=10)
    parser.add_argument("--reset-address-limit", type=int, default=3)
    parser.add_argument("--sign-in-limit", type=int, default=50)
    arguments = parser.parse_args()

    check_reset_caller_budget(arguments.base_url, arguments.reset_caller_limit)
    check_reset_address_budget(arguments.base_url, arguments.reset_address_limit)
    check_sign_in_budget(arguments.base_url, arguments.sign_in_limit)
    print("shared limits ok: every budget tripped where it should, across separate connections")


if __name__ == "__main__":
    sys.exit(main())
