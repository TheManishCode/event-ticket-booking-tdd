"""A small in-process sliding-window limiter for authentication attempts.

The shape is deliberate. Each key holds a deque of the moments its attempts
happened, and an attempt is allowed only if the deque holds fewer than the limit
inside the window; the oldest moments fall out as the window slides, so there is
no fixed-window edge where a caller gets two budgets back to back. The clock is
injectable, which is how the tests move time without sleeping.

What a key is matters more than the algorithm. Sign-in failures are metered by
client address and by email address, because either one alone is a hole: by
address alone lets a botnet spend one attempt each, and by email alone lets one
attacker lock every account they can name. The address comes from the real
caller, not from a header a client can set: a forwarding header is believed only
when the hop that wrote it is a published edge, and a peer that is neither our
proxy nor an edge is metered as itself.

Single-process state is enough for one container and keeps the kata dependency
free. A deployment with more than one API process needs a shared store, which is
recorded in docs/improvements.md rather than half-built here; two containers
currently double every budget.
"""
import ipaddress
import logging
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.shared_limits import booking_window, public_window


class SlidingWindowLimiter:
    """Count recent attempts per key and say how long a caller must wait."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        window: Callable[[], float] | None = None,
        limit: Callable[[], int] | None = None,
    ) -> None:
        self._clock = clock
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._window_setting = window or (lambda: float(get_settings().auth_attempt_window_seconds))
        self._limit_setting = limit or (lambda: get_settings().auth_max_attempts)

    def _window(self) -> float:
        return self._window_setting()

    def _limit(self) -> int:
        return self._limit_setting()

    def retry_after(self, key: str) -> int:
        """Seconds the caller must wait, or 0 when the key may try now."""
        now = self._clock()
        window = self._window()
        with self._lock:
            attempts = self._attempts.get(key)
            if not attempts:
                return 0
            while attempts and now - attempts[0] > window:
                attempts.popleft()
            if len(attempts) < self._limit():
                return 0
            return max(1, int(window - (now - attempts[0])) + 1)

    def record_failure(self, key: str) -> None:
        """Count one failed attempt against the key."""
        now = self._clock()
        with self._lock:
            self._attempts[key].append(now)

    def clear(self, key: str) -> None:
        """Forget a key's history, used after a successful sign-in."""
        with self._lock:
            self._attempts.pop(key, None)

    def reset(self) -> None:
        """Drop every key. Tests use this; nothing in the app calls it."""
        with self._lock:
            self._attempts.clear()


login_limiter = SlidingWindowLimiter()


class ProgressiveBackoff:
    """Slow repeated failures down instead of locking anybody out.

    The key is whatever was typed, never whether an account exists, so a wrong
    password for a real account and a wrong password for an unknown one cost the
    same and answer the same. Nothing here refuses a correct password: the delay
    is a cost on guessing, not a lock on the owner.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        after: Callable[[], int] | None = None,
        step: Callable[[], float] | None = None,
        cap: Callable[[], float] | None = None,
        window: Callable[[], float] | None = None,
    ) -> None:
        self._clock = clock
        self._after = after or (lambda: get_settings().login_backoff_after)
        self._step = step or (lambda: get_settings().login_backoff_step_seconds)
        self._cap = cap or (lambda: get_settings().login_backoff_max_seconds)
        self._window = window or (lambda: float(get_settings().login_address_window_seconds))
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        now = self._clock()
        window = self._window()
        attempts = self._failures[key]
        while attempts and now - attempts[0] > window:
            attempts.popleft()
        return attempts

    def record_failure(self, key: str) -> float:
        """Count one failure and return how long this caller should be made to wait."""
        with self._lock:
            attempts = self._recent(key)
            attempts.append(self._clock())
            over = len(attempts) - self._after()
            if over <= 0:
                return 0.0
            return min(self._step() * (2 ** (over - 1)), self._cap())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def failures(self, key: str) -> int:
        with self._lock:
            return len(self._recent(key))

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


# Failures per address, so an address that is clearly guessing is answered 429
# rather than being allowed to guess forever. Deliberately generous: a campus or
# office NAT can hold dozens of people typing their own passwords.
address_failures = SlidingWindowLimiter(
    window=lambda: float(get_settings().login_address_window_seconds),
    limit=lambda: get_settings().login_address_max_failures,
)

account_backoff = ProgressiveBackoff()

# A reset request writes a message to a person, and a sign-up for an address that
# already has an account writes one too. The budget that matters for those is per
# address being written to, not per caller network: it is the owner's inbox that
# is at stake, and keying it on the network both misses the point and lets one
# caller spend everybody's allowance.
reset_email_limiter = SlidingWindowLimiter(window=lambda: 900.0, limit=lambda: 3)
register_email_limiter = SlidingWindowLimiter(window=lambda: 3600.0, limit=lambda: 5)


# The public endpoints (/api/ask, /api/tickets/{token}) need no session, so the
# window is per caller address and per path: spending the ask budget must not
# spend the redeem budget.
public_limiter = SlidingWindowLimiter(
    window=lambda: float(get_settings().public_rate_limit_window_seconds),
    limit=lambda: get_settings().public_rate_limit_requests,
)


# Booking, cancelling and holding write rows, so they are metered per caller as
# well as per account: a script cannot spin the seat counter.
booking_limiter = SlidingWindowLimiter(
    window=lambda: float(get_settings().booking_rate_limit_window_seconds),
    limit=lambda: get_settings().booking_rate_limit_requests,
)


def _networks(value: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse a comma-separated list of ranges, skipping anything that is not one."""
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for chunk in value.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            networks.append(ipaddress.ip_network(chunk, strict=False))
        except ValueError:
            continue
    return networks


def _in(value: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    return any(address.version == network.version and address in network for network in networks)


def is_trusted_proxy(host: str) -> bool:
    """Is this peer one of our own proxies, whose forwarded header we should believe?"""
    return _in(host, _networks(get_settings().trusted_proxies))


def is_edge_proxy(host: str) -> bool:
    """Is this one of the published addresses of the edge in front of us?

    Cloudflare's ranges by default, from `edge_ip_ranges`. An edge is not ours,
    but it is a proxy that appends the address it saw, so a request that reached
    us through one has a hop we can read.
    """
    return _in(host, _networks(get_settings().edge_ip_ranges))


def normalise_hop(hop: str) -> str | None:
    """The address inside one forwarded hop, or None when it is not an address.

    Proxies append what they have: `203.0.113.9`, `203.0.113.9:5678`,
    `[2001:db8::1]:443`, `2001:db8::1`. Judging the raw text splits one caller
    into several buckets, and returning something that is not an address as if it
    were a key does the same, so the address is extracted first and anything that
    will not parse is dropped rather than used.
    """
    value = hop.strip().strip('"').strip()
    if not value:
        return None
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return None
        candidate = value[1:end]
    elif value.count(":") == 1 and "." in value:
        # An IPv4 address with a port. A bare IPv6 has several colons, so this
        # cannot mistake one for a port.
        candidate = value.split(":", 1)[0]
    else:
        candidate = value
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def caller_key(
    peer: str,
    forwarded_for: str | None,
    *,
    trusted: Callable[[str], bool] | None = None,
    edge: Callable[[str], bool] | None = None,
    named_by_edge: str | None = None,
) -> str | None:
    """The address a request is metered against, or None when it cannot be known.

    Three cases, and only one of them reads a header:

    * The peer is neither our proxy nor a published edge. Then the peer is the
      caller, and a header it wrote can say anything, so nothing in it is read.
      Metering the header here would let one caller choose its own bucket.
    * The peer is our proxy and the nearest hop it recorded is a published edge.
      "Nearest hop" is the rightmost entry in X-Forwarded-For, not the socket
      peer: on this host the peer is a private Render address and the edge is one
      entry to its left. The edge overwrites the address header with the client it
      was serving, so that value is the caller. It is the one header in the chain
      the client cannot write.
    * Otherwise the chain is walked from the right, and the first hop that is
      neither ours nor an edge is the caller. Everything further left was written
      by the client.

    None means the address genuinely is not knowable: no peer at all, or a chain
    of nothing but proxies. That is returned rather than a placeholder because a
    placeholder is one bucket shared by every caller on the internet, and a
    single script could then refuse everyone. Callers that meter by address must
    skip it when this is None and lean on the shared unattributed budget instead.
    """
    is_ours = trusted or is_trusted_proxy
    is_edge = edge or is_edge_proxy
    # A peer that will not parse as an address is still a stable name for the
    # connection (a test client, a unix socket), so it is used as itself rather
    # than thrown away. Dropping it would hand that connection a shared budget or
    # none at all, and the second is a free pass.
    mine = normalise_hop(peer) or (peer.strip() or None)
    if mine is None:
        return None
    hops = [
        address
        for address in (normalise_hop(hop) for hop in (forwarded_for or "").split(","))
        if address
    ]
    if not is_ours(mine) and not is_edge(mine):
        return mine
    if hops and is_edge(hops[-1]):
        named = normalise_hop(named_by_edge or "")
        if named is not None and not is_edge(named) and not is_ours(named):
            return named
    for hop in reversed(hops):
        if not is_ours(hop) and not is_edge(hop):
            return hop
    return None


def caller_address(request: Request) -> str | None:
    """The caller address for a request, honouring the proxy and the edge in front."""
    peer = request.client.host if request.client else ""
    return caller_key(
        peer,
        request.headers.get("x-forwarded-for"),
        named_by_edge=request.headers.get(get_settings().edge_ip_header),
    )


def _per_caller_key(request: Request) -> str | None:
    """The meter key for a public endpoint, or None when the caller cannot be told apart."""
    address = caller_address(request)
    if address is None:
        return None
    return f"{request.url.path}:{address}"


def public_rate_limit(request: Request, session: Annotated[Session, Depends(get_session)]) -> None:
    """Meter a public endpoint per caller address and per path.

    A dependency rather than middleware, so the routes that need no session say
    so at the route instead of in a global list that drifts.
    """
    key = _per_caller_key(request)
    if key is None:
        # No way to tell one caller from another: a shared bucket here would let
        # one script spend everybody's budget, so this meter stands down and says
        # so rather than pretending.
        logging.getLogger("app.ratelimit").warning("public_rate_limit_no_caller_address")
        return
    wait = public_window.hit(session, key)
    if wait:
        raise AppError(
            "rate_limited",
            "Too many requests from this address. Try again shortly.",
            429,
            headers={"Retry-After": str(wait)},
        )



def booking_rate_limit(request: Request, session: Annotated[Session, Depends(get_session)]) -> None:
    """Meter the ticket write endpoints per caller address and per path."""
    key = _per_caller_key(request)
    if key is None:
        logging.getLogger("app.ratelimit").warning("booking_rate_limit_no_caller_address")
        return
    wait = booking_window.hit(session, key)
    if wait:
        raise AppError(
            "rate_limited",
            "Too many booking attempts from this address. Try again shortly.",
            429,
            headers={"Retry-After": str(wait)},
        )

